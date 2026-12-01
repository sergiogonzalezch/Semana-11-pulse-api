"""El middleware que le pone un id y un tiempo a cada request y lo deja en el log."""

# logging para la línea de cada request; time para el reloj; uuid para el id
import logging
import time
import uuid

# BaseHTTPMiddleware: el molde de un middleware ASGI sobre Request/Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

# El logger de los requests
logger = logging.getLogger("pulse_api.requests")


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Un id por request (X-Request-ID) y su duración (X-Process-Time).

    Si el cliente manda su propio X-Request-ID, se respeta: así un mismo id une el log
    del cliente con el del servidor. La línea del log se escribe al final, con status y ms.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # El id del cliente (si vino) o uno nuevo
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        # Se guarda en el state: el middleware de errores lo lee si algo falla
        request.state.request_id = request_id
        # El reloj empieza antes de entrar a la app
        started = time.perf_counter()
        # La app responde (o lanza: lo atrapa el middleware de errores, que va por dentro)
        response = await call_next(request)
        # Cuánto tardó, en milisegundos con un decimal
        elapsed_ms = (time.perf_counter() - started) * 1000
        # Los dos headers van en TODA respuesta; el navegador puede leerlos por CORS
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time"] = f"{elapsed_ms:.1f}ms"
        # La línea del log: método, ruta, status, ms e id
        logger.info(
            "%s %s -> %s in %.1fms [%s]",
            request.method, request.url.path, response.status_code, elapsed_ms, request_id,
        )
        # La respuesta sigue su camino
        return response
