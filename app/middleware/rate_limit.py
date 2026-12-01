"""El middleware que limita los requests por IP: uno general y uno más estricto en el login."""

# math.ceil para los segundos de Retry-After; time para la ventana
import math
import time

# BaseHTTPMiddleware y los tipos de Starlette
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

# Los límites salen de la configuración
from app.config import settings

# La ruta del login: tiene su propio límite, más bajo
LOGIN_PATH = "/api/v1/auth/token"


class FixedWindowLimiter:
    """Cuenta requests por IP en ventanas de 60 segundos. Vive en la memoria del proceso:
    con varios workers, cada uno cuenta por su lado (la Week 11 lo comparte con Redis)."""

    def __init__(self, limit: int, window_seconds: float = 60.0) -> None:
        # Cuántos requests caben en una ventana, y cuánto dura
        self.limit = limit
        self.window = window_seconds
        # ip -> (inicio de la ventana, requests en esa ventana)
        self._hits: dict[str, tuple[float, int]] = {}

    def hit(self, key: str) -> tuple[bool, int, float]:
        """Suma un request y dice si pasa. Devuelve (pasa, restantes, segundos al reset)."""
        now = time.monotonic()
        start, count = self._hits.get(key, (now, 0))
        # La ventana venció: se empieza otra
        if now - start >= self.window:
            start, count = now, 0
        # Un request más en esta ventana
        count += 1
        self._hits[key] = (start, count)
        # Cuánto falta para que la ventana se reinicie
        reset_in = max(self.window - (now - start), 0.0)
        # Pasa mientras no se pase del límite
        allowed = count <= self.limit
        remaining = max(self.limit - count, 0)
        return allowed, remaining, reset_in


# Los dos contadores, creados con los límites de Settings al importar
general_limiter = FixedWindowLimiter(settings.rate_limit_per_minute)
login_limiter = FixedWindowLimiter(settings.login_rate_limit_per_minute)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """30 requests por minuto por IP en general, 5 en el login. Pasarse es un 429.

    La respuesta 429 lleva Retry-After (segundos), y las que pasan llevan X-RateLimit-Limit
    y X-RateLimit-Remaining para que el cliente sepa cuánto le queda.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # La IP del cliente: la del socket (en producción, detrás de un proxy, se lee de
        # X-Forwarded-For, pero solo cuando el proxy es de confianza)
        ip = request.client.host if request.client else "unknown"
        # El login tiene su contador; todo lo demás, el general
        limiter = login_limiter if request.url.path == LOGIN_PATH else general_limiter
        allowed, remaining, reset_in = limiter.hit(ip)
        # Se pasó: 429 con el formato de error y Retry-After
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": f"Demasiados requests: espera {math.ceil(reset_in)} s",
                    "error_code": "RATE_LIMITED",
                    "status_code": 429,
                },
                headers={
                    "Retry-After": str(math.ceil(reset_in)),
                    "X-RateLimit-Limit": str(limiter.limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
        # Pasa: se atiende y se agregan los headers del límite
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limiter.limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
