"""El caché de la API en Redis: las keys de cada recurso, y leer y escribir sin que un Redis
caído tumbe un request."""

# asyncio para esperar el lock; logging para avisar; random para el jitter
import asyncio
import logging
import random
# Los tipos de la función que trae el dato de la base
from collections.abc import Awaitable, Callable

# La respuesta que lleva el JSON tal cual; el cliente de Redis y su excepción base
from fastapi import Response
from redis.asyncio import Redis
from redis.exceptions import RedisError

# El logger del caché
logger = logging.getLogger("pulse_api.cache")

# De dónde salió una respuesta: el valor del header X-Cache
HIT = "HIT"  # de Redis, sin tocar la base
MISS = "MISS"  # de la base, y quedó guardada en Redis para el siguiente
BYPASS = "BYPASS"  # de la base, y no se guarda: no es la misma para todos

# Los patrones para invalidar grupos de keys con SCAN
POSTS_PATTERN = "cache:post:*"
POSTS_LIST_PATTERN = "cache:posts:list:*"

# El lock contra la estampida: si quien reconstruye la key se cae, el lock vence solo
LOCK_SECONDS = 5
# Quien no ganó el lock revisa Redis cada 50 ms, hasta 20 veces (1 segundo en total)
LOCK_WAIT_STEPS = 20
LOCK_WAIT_INTERVAL = 0.05


# Las keys, en un solo lugar: el GET que lee y el service que escribe usan la misma
# función, así nunca escriben el formato distinto ("post:1" contra "posts:1").
def post_key(post_id: int) -> str:
    # cache:post:1
    return f"cache:post:{post_id}"


def posts_list_key(
    skip: int,
    limit: int,
    status: str | None,
    category_id: int | None,
    tag: str | None,
    author_id: int | None,
) -> str:
    # Cada combinación de página y filtros es una lista distinta; "-" significa sin filtro
    parts = [skip, limit, status, category_id, tag, author_id]
    return "cache:posts:list:" + ":".join("-" if part is None else str(part) for part in parts)


def user_key(user_id: int) -> str:
    # cache:user:2
    return f"cache:user:{user_id}"


def jittered(ttl: int) -> int:
    """El TTL más o menos un 10% al azar: las keys creadas en el mismo segundo (después de
    un deploy, de un flush) no vencen todas en el mismo segundo."""
    # 10% del TTL, al menos 1 segundo
    spread = max(1, ttl // 10)
    return ttl + random.randint(-spread, spread)


def json_response(body: str, source: str) -> Response:
    """El JSON, ya serializado, sale tal cual: ni FastAPI ni Pydantic lo vuelven a armar.

    X-Cache dice de dónde salió (HIT, MISS o BYPASS), como lo hacen los CDN."""
    # El cuerpo tal cual, con el Content-Type de siempre y el header nuevo
    return Response(
        content=body, media_type="application/json", headers={"X-Cache": source}
    )


class Cache:
    """Lectura y escritura en Redis que nunca rompen un request.

    Si Redis no contesta, get devuelve None (un miss) y set no hace nada: la respuesta sale
    de la base, más lenta, pero sale. Cada fallo queda en el log como aviso.
    """

    # El cliente con su pool; lo crea el lifespan y lo entrega get_redis
    def __init__(self, client: Redis) -> None:
        self.client = client

    async def get(self, key: str) -> str | None:
        # None si la key no existe, si venció o si Redis no contesta
        try:
            return await self.client.get(key)
        # Redis caído o lento: se avisa, y cuenta como un miss
        except RedisError as exc:
            logger.warning("cache get %s failed: %s", key, exc)
            return None

    async def set(self, key: str, value: str, ttl: int) -> None:
        # ex=: el valor y su vencimiento en un solo comando (SET key value EX ttl), con jitter
        try:
            await self.client.set(key, value, ex=jittered(ttl))
        # Sin Redis no se guarda: el siguiente request también irá a la base
        except RedisError as exc:
            logger.warning("cache set %s failed: %s", key, exc)

    async def delete(self, *keys: str) -> None:
        # Borrar una key que no existe no es un error: DEL devuelve 0 y ya
        try:
            await self.client.delete(*keys)
        # Si no se pudo borrar, la key vencerá por su TTL
        except RedisError as exc:
            logger.warning("cache delete %s failed: %s", " ".join(keys), exc)

    async def delete_pattern(self, pattern: str) -> int:
        """Borra todas las keys que coinciden con el patrón. Devuelve cuántas borró.

        SCAN y no KEYS: KEYS recorre todas las keys de una vez y bloquea a Redis mientras
        tanto; SCAN las trae de a poco y Redis sigue atendiendo a los demás."""
        # Cuántas se borraron
        deleted = 0
        try:
            # scan_iter pide un lote tras otro hasta que el cursor vuelve a 0
            async for key in self.client.scan_iter(match=pattern, count=100):
                deleted += await self.client.delete(key)
        # Si Redis se cae a la mitad, lo que quedó vencerá por TTL
        except RedisError as exc:
            logger.warning("cache delete %s failed: %s", pattern, exc)
        # Cuántas keys borró (0 si Redis no estaba)
        return deleted

    async def get_or_set(
        self,
        key: str,
        ttl: int,
        # La función que va a la base si la key no está: devuelve (JSON, se puede cachear)
        fetch: Callable[[], Awaitable[tuple[str, bool]]],
    ) -> tuple[str, str]:
        """Cache-aside: Redis primero; si no está, la base, y se guarda para el siguiente.

        fetch trae el dato de la base y dice si se puede cachear. Devuelve el JSON y de
        dónde salió: HIT, MISS o BYPASS. Si cien requests llegan a la vez a una key que no
        está, solo UNO va a la base (el que gana el lock); los demás esperan su resultado."""
        # 1. Redis: si está, se devuelve sin tocar la base
        cached = await self.get(key)
        if cached is not None:
            return cached, HIT
        # 2. No está: la reconstruye solo quien gana el lock
        if await self._acquire(key):
            try:
                return await self._fill(key, ttl, fetch)
            # El lock se suelta pase lo que pase, también si fetch lanza un 404
            finally:
                await self._release(key)
        # 3. Otro la está reconstruyendo: se espera a que aparezca en Redis
        for _ in range(LOCK_WAIT_STEPS):
            await asyncio.sleep(LOCK_WAIT_INTERVAL)
            cached = await self.get(key)
            # Llegó: salió de Redis, sin tocar la base
            if cached is not None:
                return cached, HIT
        # 4. No apareció (era un borrador, un 404, o tardó demasiado): a la base, como siempre
        return await self._fill(key, ttl, fetch)

    async def _fill(
        self, key: str, ttl: int, fetch: Callable[[], Awaitable[tuple[str, bool]]]
    ) -> tuple[str, str]:
        # La base (un 404 sale de aquí como excepción, y no se cachea)
        value, cacheable = await fetch()
        # Lo que no es igual para todos no se guarda
        if not cacheable:
            return value, BYPASS
        # Se guarda con su TTL, y el siguiente request será un hit
        await self.set(key, value, ttl)
        return value, MISS

    async def _acquire(self, key: str) -> bool:
        # SET NX: solo lo crea si no existe, así que lo gana uno solo; EX: vence solo
        try:
            return bool(await self.client.set(f"lock:{key}", "1", nx=True, ex=LOCK_SECONDS))
        # Sin Redis no hay con quién coordinarse: cada request va a la base
        except RedisError:
            return True

    async def _release(self, key: str) -> None:
        # Borrar el lock deja pasar al siguiente que lo necesite
        await self.delete(f"lock:{key}")
