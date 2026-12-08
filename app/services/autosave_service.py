"""El autoguardado del editor: lo que alguien está escribiendo, guardado cada pocos segundos.

Son datos de la sesión de trabajo, efímeros y de una sola persona: un hash de Redis por
usuario, con TTL. No es caché: Redis es el único lugar donde viven. Sin Redis, no hay
autoguardado (un 503), pero el resto de la API sigue funcionando.
"""

# La hora del guardado, en UTC
from datetime import UTC, datetime

# El cliente de Redis y su excepción base
from redis.asyncio import Redis
from redis.exceptions import RedisError

# El TTL sale de Settings; los errores de dominio, de exceptions
from app.config import settings
from app.exceptions import NotFoundError, ServiceUnavailableError
from app.schemas.autosave import AutosaveResponse, AutosaveUpdate


def autosave_key(user_id: int) -> str:
    # Una key por usuario: autosave:user:2
    return f"autosave:user:{user_id}"


class AutosaveService:
    """Leer, guardar y descartar el autoguardado de un usuario."""

    # El cliente de Redis de la app: este service no usa la base
    def __init__(self, client: Redis) -> None:
        self.client = client

    async def get(self, user_id: int) -> AutosaveResponse:
        # Todos los campos y lo que le queda de vida, en un solo viaje a Redis
        key = autosave_key(user_id)
        try:
            # transaction=False: un pipeline sin MULTI, solo para ahorrar viajes
            async with self.client.pipeline(transaction=False) as pipe:
                pipe.hgetall(key)
                pipe.ttl(key)
                fields, ttl = await pipe.execute()
        # Redis es el único lugar donde vive: sin él, no hay respuesta posible
        except RedisError as exc:
            raise ServiceUnavailableError("El autoguardado no está disponible ahora") from exc
        # Un hash vacío: nunca se guardó, se descartó o venció
        if not fields:
            raise NotFoundError("El autoguardado del usuario", user_id)
        # Redis guarda texto: post_id vuelve a ser número y saved_at, fecha
        return AutosaveResponse(**fields, expires_in=ttl)

    async def save(self, user_id: int, data: AutosaveUpdate) -> AutosaveResponse:
        """Guarda los campos que llegaron (HSET cambia solo esos) y renueva el TTL: mientras
        el editor siga escribiendo, su borrador no vence."""
        # Solo lo que llegó con valor; Redis guarda texto, así que todo va como str
        fields = {name: str(value) for name, value in data.model_dump(exclude_none=True).items()}
        # Y la hora del guardado, siempre
        fields["saved_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        key = autosave_key(user_id)
        try:
            # MULTI/EXEC: los campos y el TTL nuevo, juntos
            async with self.client.pipeline(transaction=True) as pipe:
                pipe.hset(key, mapping=fields)
                pipe.expire(key, settings.autosave_ttl_seconds)
                await pipe.execute()
        # Sin Redis no se guarda: el cliente tiene que saberlo (y conservar su texto)
        except RedisError as exc:
            raise ServiceUnavailableError("El autoguardado no está disponible ahora") from exc
        # Devuelve el hash completo: también los campos de guardados anteriores
        return await self.get(user_id)

    async def discard(self, user_id: int) -> None:
        # DEL: el editor publicó o descartó el borrador
        try:
            await self.client.delete(autosave_key(user_id))
        # Sin Redis no se puede descartar: 503
        except RedisError as exc:
            raise ServiceUnavailableError("El autoguardado no está disponible ahora") from exc
