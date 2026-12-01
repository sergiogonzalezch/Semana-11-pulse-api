"""El canal en tiempo real: un WebSocket por pestaña, autenticado con el access token."""

# Path para ubicar el HTML de prueba
from pathlib import Path

# jwt para sus excepciones; las piezas de WebSocket y status para los códigos de cierre
import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse

# La fábrica de sesiones (no get_db), el modelo y los repositories
from app.database import async_session_factory
from app.models import User
from app.realtime import manager
from app.repositories.notification_repository import NotificationRepository
from app.repositories.user_repository import UserRepository
# La verificación del token: la misma de las rutas HTTP
from app.security import ACCESS, decode_token

# Un router aparte para el WebSocket: las dependencias de /notifications (OAuth2 lee el
# header Authorization de un Request) no sirven en un WebSocket.
router = APIRouter(prefix="/ws", tags=["realtime"])

# El cliente de prueba: app/static/ws_client.html
CLIENT_HTML = Path(__file__).resolve().parent.parent / "static" / "ws_client.html"


async def authenticate(token: str | None) -> tuple[User, int] | None:
    """El usuario del token y cuántas notificaciones tiene sin leer, o None si no sirve.

    Abre su propia sesión y la cierra al terminar. Con Depends(get_db), la sesión viviría
    lo que dura la conexión (horas): el WebSocket solo necesita la base para entrar.
    """
    # Sin token no hay a quién conectar
    if token is None:
        return None
    # Firma, exp y tipo: un token vencido o adulterado no entra
    try:
        payload = decode_token(token, ACCESS)
    except jwt.InvalidTokenError:
        return None
    # Una sesión corta: se abre, se consulta y se cierra antes de aceptar
    async with async_session_factory() as db:
        user = await UserRepository(db).get(int(payload["sub"]))
        # Borrado o desactivado: tampoco entra
        if user is None or not user.is_active:
            return None
        # Lo que no leyó mientras estaba desconectado
        unread = await NotificationRepository(db).count_unread(user.id)
    # El usuario y su contador
    return user, unread


@router.websocket("/notifications")
async def notifications_socket(websocket: WebSocket, token: str | None = None) -> None:
    """ws://.../api/v1/ws/notifications?token=<access token>. El navegador no deja poner
    headers en un WebSocket: el token viaja en la query string."""
    # Se valida ANTES de aceptar
    auth = await authenticate(token)
    if auth is None:
        # Cerrar sin aceptar: el handshake termina en un HTTP 403
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    user, unread = auth
    # Acepta y registra la conexión bajo el id del usuario
    await manager.connect(user.id, websocket)
    # El primer mensaje: quién eres y cuántas tienes pendientes
    await websocket.send_json({"type": "connected", "user": user.username, "unread": unread})
    try:
        # Mientras la conexión siga abierta, se espera lo que mande el cliente
        while True:
            text = await websocket.receive_text()
            # El cliente puede preguntar si la conexión sigue viva
            if text == "ping":
                await websocket.send_json({"type": "pong"})
    # El cliente cerró (o se cayó): se quita del manager. No es un error.
    except WebSocketDisconnect:
        manager.disconnect(user.id, websocket)


# GET /ws/client: una página para probar el WebSocket desde el navegador
@router.get("/client", include_in_schema=False)
async def websocket_client() -> FileResponse:
    # El mismo origen que la API: el login con fetch no choca con CORS
    return FileResponse(CLIENT_HTML)
