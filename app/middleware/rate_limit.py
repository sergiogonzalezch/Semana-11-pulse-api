"""Rate limiting en Redis: cuántos requests por minuto acepta la API de cada usuario (o IP).

Los contadores viven en Redis y no en la memoria del proceso: todos los workers y todos los
servidores cuentan en el mismo lugar, y un reinicio de la API no los borra.
"""

# logging para avisar; math.ceil para redondear la espera; time para el reloj; uuid4 para
# que cada request sea un miembro distinto del sorted set
import logging
import math
import time
from collections.abc import Awaitable, Callable
from uuid import uuid4

# jwt para la excepción de un token inválido; el request, la respuesta y el JSON del 429
import jwt
from fastapi import Request, Response
from fastapi.responses import JSONResponse
# El cliente de Redis y su excepción base
from redis.asyncio import Redis
from redis.exceptions import RedisError

# Los límites salen de Settings; la verificación del token, de security
from app.config import settings
from app.security import ACCESS, decode_token

# El logger del rate limiter
logger = logging.getLogger("pulse_api.rate_limit")

# El login tiene su propio límite, más estricto: es la puerta de la fuerza bruta
LOGIN_PATH = "/api/v1/auth/token"
# La ventana: un minuto
WINDOW_SECONDS = 60


def client_ip(request: Request) -> str:
    # La IP del cliente (detrás de un proxy sería la del proxy: Semana 16)
    return request.client.host if request.client else "unknown"


def client_key(request: Request) -> str:
    """Quién cuenta: el usuario del access token si viene uno válido; si no, la IP.

    Por usuario es más justo: cien personas detrás de la misma red (una oficina, una VPN)
    comparten IP, pero cada una tiene su cuota."""
    # El header Authorization, si vino
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        # Solo la firma y el vencimiento: aquí no se lee la base (eso lo hace la ruta)
        try:
            payload = decode_token(auth.removeprefix("Bearer "), ACCESS)
            return f"user:{payload['sub']}"
        # Un token inválido no gana una cuota propia: cuenta por su IP
        except jwt.InvalidTokenError:
            pass
    # Sin token (o con uno que no sirve): la IP
    return f"ip:{client_ip(request)}"


async def fixed_window(client: Redis, key: str, limit: int) -> tuple[bool, int, int]:
    """Ventana fija: un contador por llave y por minuto (INCR). Devuelve (se permite, cuántos
    quedan, el epoch en que empieza la ventana siguiente)."""
    # El número de la ventana: todos los requests del mismo minuto comparten contador
    window = int(time.time() // WINDOW_SECONDS)
    redis_key = f"ratelimit:{key}:{window}"
    # MULTI/EXEC: los dos comandos llegan juntos. EXPIRE ... NX pone el TTL solo si la key
    # todavía no tiene: lo pone el primer request del minuto, y nadie lo alarga después
    async with client.pipeline(transaction=True) as pipe:
        pipe.incr(redis_key)
        pipe.expire(redis_key, WINDOW_SECONDS, nx=True)
        count, _ = await pipe.execute()
    # Cuándo se reinicia: el comienzo del minuto siguiente
    reset_at = (window + 1) * WINDOW_SECONDS
    # Pasó si el contador no superó el límite; lo que queda nunca es negativo
    return count <= limit, max(0, limit - count), reset_at


async def sliding_window(client: Redis, key: str, limit: int) -> tuple[bool, int]:
    """Ventana deslizante: un sorted set con la hora de cada request como score. Cuenta los
    del último minuto exacto, no los del minuto del reloj. Devuelve (se permite, segundos de
    espera)."""
    # La hora actual con decimales: es el score de este request
    now = time.time()
    redis_key = f"ratelimit:{key}"
    # Fuera los que ya tienen más de un minuto; cuántos quedan, y el más viejo de ellos
    async with client.pipeline(transaction=True) as pipe:
        pipe.zremrangebyscore(redis_key, 0, now - WINDOW_SECONDS)
        pipe.zcard(redis_key)
        pipe.zrange(redis_key, 0, 0, withscores=True)
        _, count, oldest = await pipe.execute()
    # Lleno: no se cuenta, y se espera a que el más viejo salga de la ventana
    if count >= limit:
        return False, math.ceil(oldest[0][1] + WINDOW_SECONDS - now)
    # Hay lugar: este request entra con un miembro único (dos requests en el mismo
    # microsegundo serían el mismo miembro), y la key vence si nadie vuelve a intentar
    async with client.pipeline(transaction=True) as pipe:
        pipe.zadd(redis_key, {f"{now}:{uuid4().hex[:8]}": now})
        pipe.expire(redis_key, WINDOW_SECONDS)
        await pipe.execute()
    # Se permite, sin espera
    return True, 0


def too_many_requests(limit: int, retry_after: int) -> JSONResponse:
    """El 429, con el formato de errores de siempre y los headers que un cliente bien hecho lee."""
    return JSONResponse(
        status_code=429,
        # El cuerpo: el mismo formato que el resto de los errores de la API
        content={
            "detail": f"Demasiados requests: el límite es {limit} por minuto",
            "error_code": "RATE_LIMITED",
            "status_code": 429,
        },
        # Retry-After: los segundos que el cliente debe esperar (RFC 9110); Reset: el epoch
        headers={"Retry-After": str(retry_after), "X-RateLimit-Limit": str(limit),
                 "X-RateLimit-Remaining": "0",
                 "X-RateLimit-Reset": str(int(time.time()) + retry_after)},
    )


async def rate_limit_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    # El preflight de CORS no cuenta (normalmente lo responde CORS antes de llegar aquí)
    if request.method == "OPTIONS":
        return await call_next(request)
    # El cliente de Redis que creó el lifespan, y el límite general
    client: Redis = request.app.state.redis
    limit = settings.rate_limit_per_minute
    try:
        # El login primero: 5 por minuto por IP (en el login todavía no hay usuario)
        if request.method == "POST" and request.url.path == LOGIN_PATH:
            login_limit = settings.login_rate_limit_per_minute
            allowed, retry_after = await sliding_window(client, f"login:{client_ip(request)}",
                                                        login_limit)
            # Pasó del límite del login: 429 sin llegar a bcrypt
            if not allowed:
                logger.warning("login rate limit exceeded for %s", client_ip(request))
                return too_many_requests(login_limit, retry_after)
        # Todo request cuenta para el límite general: por usuario, o por IP
        key = client_key(request)
        allowed, remaining, reset_at = await fixed_window(client, key, limit)
    # Redis no contesta: fail-open. Mejor una API sin límite un rato que una API caída
    except RedisError as exc:
        logger.warning("rate limiter unavailable, request allowed: %s", exc)
        return await call_next(request)
    # Pasó del límite general: 429, sin llegar al router ni a la base
    if not allowed:
        logger.warning("rate limit exceeded for %s (%d per minute)", key, limit)
        return too_many_requests(limit, math.ceil(reset_at - time.time()))
    # Dentro del límite: el request sigue
    response = await call_next(request)
    # Cuánto le queda y cuándo se reinicia, para que un cliente bien hecho se frene solo
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    response.headers["X-RateLimit-Reset"] = str(reset_at)
    return response
