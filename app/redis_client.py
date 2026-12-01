"""La conexión con Redis: un cliente con su pool para toda la app, y la revisión del arranque."""

# logging para avisar si Redis no contesta
import logging

# Request para leer app.state; el cliente async y la excepción base de redis-py
from fastapi import Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

# La URL y los valores del pool
from app.config import settings

# El logger de Redis, con el mismo prefijo que el resto de la app
logger = logging.getLogger("pulse_api.redis")


def create_redis_client() -> Redis:
    """Un cliente con su pool de conexiones. No conecta todavía: el pool abre una conexión
    la primera vez que se usa, y la reutiliza en los requests siguientes."""
    return Redis.from_url(
        # La URL de Settings; str en vez de bytes en cada respuesta
        settings.redis_url,
        decode_responses=True,
        # Como el pool de SQLAlchemy: un máximo de conexiones abiertas a la vez
        max_connections=settings.redis_max_connections,
        # Si Redis no contesta en este tiempo, el comando falla en vez de colgar el request
        socket_timeout=settings.redis_socket_timeout,
        socket_connect_timeout=settings.redis_socket_timeout,
    )


async def check_redis(client: Redis) -> str | None:
    """La versión de Redis, o None si no contesta.

    A diferencia de la base, Redis NO es obligatorio para arrancar: sin él la API funciona,
    más lenta (sin caché) y con menos protección (sin rate limit). Se avisa y se sigue.
    """
    try:
        # INFO server trae, entre otras cosas, la versión del servidor
        info = await client.info("server")
    # Sin servidor, puerto equivocado, timeout: todas heredan de RedisError
    except RedisError as exc:
        # Lo que va después de la @: si la URL lleva la contraseña de Redis, no sale en el log
        where = settings.redis_url.rsplit("@", 1)[-1]
        logger.warning("redis unavailable at %s: %s", where, exc)
        return None
    # "7.4.12"
    return info["redis_version"]


async def get_redis(request: Request) -> Redis:
    """La dependencia: el cliente que creó el lifespan. No abre conexiones: las toma del pool."""
    # app.state.redis lo guardó el lifespan al arrancar
    return request.app.state.redis
