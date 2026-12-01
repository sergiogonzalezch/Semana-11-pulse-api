"""Las conexiones WebSocket abiertas, por usuario, y el envío de mensajes a quien esté conectado."""

# logging para avisar de una conexión muerta; defaultdict crea el set de cada usuario
import logging
from collections import defaultdict
from typing import Any

# El objeto de cada conexión abierta
from fastapi import WebSocket

# El logger del módulo, con el mismo prefijo que el resto de la app
logger = logging.getLogger("pulse_api.realtime")


class ConnectionManager:
    """Quién está conectado ahora. Vive en la memoria de ESTE proceso: con dos workers de
    uvicorn, cada uno tiene su propio manager (la Week 11 lo resuelve con Redis pub/sub)."""

    def __init__(self) -> None:
        # user_id -> sus conexiones: un usuario con dos pestañas tiene dos
        self.active: dict[int, set[WebSocket]] = defaultdict(set)

    async def connect(self, user_id: int, websocket: WebSocket) -> None:
        # Completa el handshake (101 Switching Protocols) y la registra
        await websocket.accept()
        self.active[user_id].add(websocket)

    def disconnect(self, user_id: int, websocket: WebSocket) -> None:
        # La quita; si era la última de ese usuario, quita también su entrada
        connections = self.active.get(user_id)
        if connections is not None:
            connections.discard(websocket)
            # Sin conexiones: el usuario ya no está en el dict
            if not connections:
                del self.active[user_id]

    def count(self) -> int:
        # Cuántas conexiones hay abiertas, sumando las de todos los usuarios
        return sum(len(connections) for connections in self.active.values())

    async def send_to_user(self, user_id: int, message: dict[str, Any]) -> int:
        """Manda el mensaje (como JSON) a cada conexión del usuario. Devuelve a cuántas llegó.

        Si no está conectado, no pasa nada: la notificación ya está guardada en la base.
        """
        delivered = 0
        # list(...): una copia, porque disconnect puede cambiar el set mientras se recorre
        for websocket in list(self.active.get(user_id, ())):
            try:
                await websocket.send_json(message)
                delivered += 1
            # Una conexión que se cayó sin avisar: se descarta y se sigue con las demás
            except Exception as exc:
                logger.warning("dropping dead websocket of user %s: %r", user_id, exc)
                self.disconnect(user_id, websocket)
        # Cuántas pestañas la recibieron
        return delivered


# Una sola instancia para toda la app: la importan el endpoint y quien manda avisos
manager = ConnectionManager()
