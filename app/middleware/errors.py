"""El middleware que convierte un error no manejado en un 500 con el mismo formato de error."""

# logging para el traceback; la app de Starlette para armar la respuesta de error
import logging
from typing import Any

# BaseHTTPMiddleware y los tipos de Starlette
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

# La configuración: en producción el 500 no cuenta qué falló
from app.config import settings

# El logger de los errores
logger = logging.getLogger("pulse_api.errors")

# El mismo formato que los errores de negocio: detail, error_code y status_code
INTERNAL_ERROR = "INTERNAL_ERROR"


class ErrorHandlingMiddleware(BaseHTTPMiddleware):
    """Atrapa cualquier excepción que no hayan manejado los handlers de la app.

    Sin esto, una excepción sale como el 500 genérico de Starlette: texto plano, sin el
    formato JSON de la API y sin el request_id que permite buscarla en el log. Los errores
    de negocio (PulseError) NO pasan por aquí: los maneja el handler de main.py.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            # La app responde normalmente
            return await call_next(request)
        # Cualquier error que llegue hasta aquí es un 500
        except Exception as exc:
            # La traza completa al log, con el id del request para encontrarla
            request_id = getattr(request.state, "request_id", None)
            logger.exception("unhandled error [%s] on %s %s",
                             request_id, request.method, request.url.path)
            # El JSON de error, siempre con el request_id
            body: dict[str, Any] = {
                "detail": "Error interno del servidor",
                "error_code": INTERNAL_ERROR,
                "status_code": 500,
                "request_id": request_id,
            }
            # En desarrollo, además, qué falló (en producción no se filtra nada)
            if settings.app_env == "development":
                body["debug"] = f"{type(exc).__name__}: {exc}"
            # 500 con el JSON de la API
            return JSONResponse(status_code=500, content=body)
