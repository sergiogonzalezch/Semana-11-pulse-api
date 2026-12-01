"""El punto de entrada: la app de FastAPI, su arranque, sus middlewares y sus errores."""

# logging para configurar el formato; time para el uptime
import logging
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

# FastAPI, CORS, Request y el formato de error de FastAPI
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# El router con toda la v1 de la API
from app.api import api_router
# La configuración, la base (arranque y pool) y el manager de WebSockets
from app.config import settings
from app.database import check_database, engine
from app.exceptions import (
    DuplicateError,
    FileTooLargeError,
    ForbiddenError,
    InUseError,
    NotFoundError,
    PulseError,
    UnauthorizedError,
    UnsupportedMediaTypeError,
)
# Los tres middlewares, de dentro hacia fuera
from app.middleware.errors import ErrorHandlingMiddleware
from app.middleware.rate_limit import RateLimitMiddleware
from app.middleware.request_logging import RequestLoggingMiddleware
from app.realtime import manager

# El logger de la app
logger = logging.getLogger("pulse_api")

# Cuándo arrancó: para el uptime del health check
STARTED_AT = time.monotonic()

# Qué status HTTP es cada error de negocio
ERROR_STATUS: dict[type[PulseError], int] = {
    UnauthorizedError: 401,
    ForbiddenError: 403,
    NotFoundError: 404,
    DuplicateError: 409,
    InUseError: 409,
    FileTooLargeError: 413,
    UnsupportedMediaTypeError: 415,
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
    logger.info("%s %s ready on :8000", settings.app_name, settings.version)
    # Aquí corre la app: el yield separa el arranque del apagado
    yield
    # Al apagar: se cierran las conexiones del pool
    await engine.dispose()
    logger.info("database connections closed")


# La app; lifespan es el arranque/apagado; version y docs salen de Settings
app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    lifespan=lifespan,
)

# --- Middlewares -------------------------------------------------------------------------
# Se agregan de dentro hacia fuera: el ÚLTIMO agregado es el más externo.
# Orden final: CORS (externo) -> tracing -> errores -> rate limit (interno).
# Así un 429 o un 500 igual salen con CORS y con X-Request-ID, y quedan en el log.

# El más interno: cuenta antes de llegar a la app
app.add_middleware(RateLimitMiddleware)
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
    # Para que el navegador pueda LEER estos headers de la respuesta
    expose_headers=["X-Request-ID", "X-Process-Time", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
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
async def health() -> dict:
    """La base, el pool, el uptime y las conexiones WebSocket abiertas."""
    # Si la base no contesta, responde "down" (el request no falla por eso aquí)
    try:
        await check_database()
        database = "up"
    except RuntimeError:
        database = "down"
    # El estado del pool: cuántas conexiones hay abiertas y cuántas libres
    return {
        "status": "ok" if database == "up" else "degraded",
        "app": settings.app_name,
        "version": settings.version,
        "database": database,
        "pool": engine.pool.status(),
        "uptime_seconds": round(time.monotonic() - STARTED_AT, 1),
        "websocket_connections": manager.count(),
    }
