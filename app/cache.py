"""El caché de la API en Redis: las keys de cada recurso, y leer y escribir sin que un Redis
caído tumbe un request."""

# logging para avisar; los tipos de la función que trae el dato de la base
import logging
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
        # ex=ttl: el valor y su vencimiento en un solo comando (SET key value EX ttl)
        try:
            await self.client.set(key, value, ex=ttl)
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

    async def get_or_set(
        self,
        key: str,
        ttl: int,
        # La función que va a la base si la key no está: devuelve (JSON, se puede cachear)
        fetch: Callable[[], Awaitable[tuple[str, bool]]],
    ) -> tuple[str, str]:
        """Cache-aside: Redis primero; si no está, la base, y se guarda para el siguiente.

        fetch trae el dato de la base y dice si se puede cachear. Devuelve el JSON y de
        dónde salió: HIT, MISS o BYPASS."""
        # 1. Redis: si está, se devuelve sin tocar la base
        cached = await self.get(key)
        if cached is not None:
            return cached, HIT
        # 2. La base (un 404 sale de aquí como excepción, y no se cachea)
        value, cacheable = await fetch()
        # Lo que no es igual para todos no se guarda
        if not cacheable:
            return value, BYPASS
        # 3. Se guarda con su TTL, y el siguiente request será un hit
        await self.set(key, value, ttl)
        return value, MISS
