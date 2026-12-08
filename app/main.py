"""El punto de entrada: la app de FastAPI, su arranque, sus middlewares y sus errores."""

# logging para configurar el formato; time para el uptime
import asyncio
import logging
import time
from contextlib import asynccontextmanager, suppress
from typing import AsyncIterator

# FastAPI, CORS, Depends, Request y el formato de error de FastAPI
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
# text para el SELECT del health check; AsyncSession para tipar la sesión
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# El router con toda la v1 de la API
from app.api import api_router
# La configuración, la base (arranque, pool y sesión) y el manager de WebSockets
from app.config import settings
from app.database import check_database, engine, get_db
from app.exceptions import (
    DuplicateError,
    FileTooLargeError,
    ForbiddenError,
    InUseError,
    NotFoundError,
    PulseError,
    # Nuevo en la Semana 11: 503
    ServiceUnavailableError,
    UnauthorizedError,
    UnsupportedMediaTypeError,
)
# Los tres middlewares, de dentro hacia fuera
from app.middleware.errors import ErrorHandlingMiddleware
from app.middleware.rate_limit import rate_limit_middleware
from app.middleware.request_logging import RequestLoggingMiddleware
# El manager de WebSockets (para contar las conexiones) y el listener de pub/sub
from app.realtime import listen, manager
# El cliente de Redis: crearlo, revisarlo al arrancar y pedirlo como dependencia
from app.redis_client import check_redis, create_redis_client, get_redis

# El cliente de Redis y su excepción base, para el health check
from redis.asyncio import Redis
from redis.exceptions import RedisError

# El logger de la app
logger = logging.getLogger("pulse_api")

# Qué status HTTP es cada error de negocio
ERROR_STATUS: dict[type[PulseError], int] = {
    UnauthorizedError: 401,
    ForbiddenError: 403,
    NotFoundError: 404,
    DuplicateError: 409,
    InUseError: 409,
    FileTooLargeError: 413,
    UnsupportedMediaTypeError: 415,
    # Redis no contesta y la ruta no puede seguir sin él
    ServiceUnavailableError: 503,
}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Lo que corre al arrancar (antes de aceptar requests) y al apagar."""
    # El formato de todo el log: hora, nivel, logger y mensaje
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )
    # Sin base no hay app: si PostgreSQL no contesta, esto lanza y uvicorn no arranca
    version = await check_database()
    logger.info("database ready: %s", version)
    # Las carpetas de los archivos: uploads, outbox y analytics viven en var/
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.outbox_path.parent.mkdir(parents=True, exist_ok=True)
    settings.analytics_path.parent.mkdir(parents=True, exist_ok=True)
    # Redis: el cliente con su pool, para toda la app. Si no contesta, se avisa (lo hace
    # check_redis) y la app arranca igual: sin Redis funciona, más lenta (Week 11)
    app.state.redis = create_redis_client()
    redis_version = await check_redis(app.state.redis)
    if redis_version is not None:
        logger.info("redis connected: %s", redis_version)
    # El listener de pub/sub: corre en segundo plano mientras viva la app. Si Redis no
    # está, reintenta solo cada segundo (no frena el arranque)
    listener = asyncio.create_task(listen(app.state.redis))
    # Cuándo arrancó: el health check calcula el uptime
    app.state.started_at = time.monotonic()
    logger.info("%s %s ready on :8000", settings.app_name, settings.version)
    # Aquí corre la app: el yield separa el arranque del apagado
    yield
    # Al apagar: el listener primero (usa el cliente de Redis, que se cierra después)
    listener.cancel()
    with suppress(asyncio.CancelledError):
        await listener
    # Se cierran las conexiones del pool
    await engine.dispose()
    logger.info("database connections closed")
    # Y las del pool de Redis
    await app.state.redis.aclose()
    logger.info("redis pool closed")


# La app; lifespan es el arranque/apagado; version y docs salen de Settings
app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    lifespan=lifespan,
    openapi_tags=[
        # La sección de la Semana 11
        {"name": "autosave",
         "description": "Lo que estás escribiendo, guardado en Redis mientras escribes."},
    ],
)

# --- Middlewares -------------------------------------------------------------------------
# Se agregan de dentro hacia fuera: el ÚLTIMO agregado es el más externo.
# Orden final: CORS (externo) -> tracing -> errores -> rate limit (interno).
# Así un 429 o un 500 igual salen con CORS y con X-Request-ID, y quedan en el log.

# El más interno: cuenta antes de llegar a la app (los contadores viven en Redis)
app.middleware("http")(rate_limit_middleware)
# Atrapa los 500 que no hayan manejado los handlers
app.add_middleware(ErrorHandlingMiddleware)
# El id y el tiempo de cada request
app.add_middleware(RequestLoggingMiddleware)
# El más externo: los headers de CORS van también en los errores de los de adentro
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Headers de la respuesta que el JavaScript del navegador puede leer
    expose_headers=["X-Request-ID", "X-Process-Time", "X-RateLimit-Limit",
                    "X-RateLimit-Remaining", "X-RateLimit-Reset", "Retry-After", "X-Cache"],
)


# --- Errores -----------------------------------------------------------------------------


@app.exception_handler(PulseError)
async def pulse_error_handler(request: Request, exc: PulseError) -> JSONResponse:
    """Un solo handler para todos los errores de negocio: el mismo JSON que documenta el README."""
    # El status según la clase del error
    status_code = ERROR_STATUS.get(type(exc), 400)
    # Los headers extra: el 401 lleva WWW-Authenticate (lo pide el estándar)
    headers = {"WWW-Authenticate": "Bearer"} if status_code == 401 else None
    # El cuerpo del error, en el formato común
    return JSONResponse(
        status_code=status_code,
        content={
            "detail": exc.message,
            "error_code": exc.error_code,
            "status_code": status_code,
        },
        headers=headers,
    )


# --- Rutas -------------------------------------------------------------------------------

# Toda la API bajo /api/v1
app.include_router(api_router)


@app.get("/", tags=["health"], summary="Health check")
async def health(
    # El Request (para leer app.state), la sesión de la base y el cliente de Redis
    request: Request,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> dict:
    """`healthy` si la base y Redis contestan; `degraded` si Redis no: la API sigue
    funcionando sin caché. Sin base no hay API: eso es un 500."""
    # Una consulta mínima: si la base no contesta, falla aquí
    await db.execute(text("SELECT 1"))
    # Un PING a Redis. Si falla no es un error del request: la API funciona sin Redis
    try:
        await redis.ping()
        redis_status = "ok"
    # Sin Redis: degradado, pero la respuesta sale igual
    except RedisError:
        redis_status = "unavailable"
    # El estado (degraded si falta Redis), el servicio y su versión
    return {
        "status": "healthy" if redis_status == "ok" else "degraded",
        "service": "pulse-api",
        "version": settings.version,
        # Las dos dependencias: la base (obligatoria) y Redis (opcional)
        "database": "ok",
        "redis": redis_status,
        "uptime_seconds": round(time.monotonic() - request.app.state.started_at, 1),
        "websocket_connections": manager.count(),
        "pool": engine.pool.status(),
    }
