"""Las conexiones WebSocket abiertas, por usuario, y el envío de mensajes a quien esté conectado.

Con varios workers (o varios servidores), cada uno tiene SUS conexiones. Redis pub/sub los
une: quien manda una notificación la publica en Redis, y cada worker la reenvía a las
conexiones que tenga abiertas de ese usuario.
"""

# asyncio para esperar al reconectar; json para el mensaje que viaja por Redis
import asyncio
import json
# logging para avisar de una conexión muerta; defaultdict crea el set de cada usuario
import logging
from collections import defaultdict
# Any: un mensaje es un dict con valores de cualquier tipo
from typing import Any

# El objeto de cada conexión abierta
from fastapi import WebSocket
# El cliente de Redis y su excepción base
from redis.asyncio import Redis
from redis.exceptions import RedisError

# El logger del módulo, con el mismo prefijo que el resto de la app
logger = logging.getLogger("pulse_api.realtime")


class ConnectionManager:
    """Quién está conectado ahora. Vive en la memoria de ESTE proceso: con dos workers de
    uvicorn, cada uno tiene su propio manager. Por eso los avisos pasan por Redis pub/sub."""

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

# El canal de cada usuario: notifications:user:2. Cada worker escucha el patrón completo
CHANNEL_PREFIX = "notifications:user:"
CHANNEL_PATTERN = CHANNEL_PREFIX + "*"


async def publish(client: Redis, user_id: int, message: dict[str, Any]) -> int:
    """Publica el mensaje en el canal del usuario. Devuelve cuántos suscriptores lo recibieron
    (uno por worker vivo). Si Redis no contesta, lanza RedisError: decide quien publica."""
    # Pub/sub manda texto: el dict viaja como JSON
    return await client.publish(f"{CHANNEL_PREFIX}{user_id}", json.dumps(message))


async def listen(client: Redis) -> None:
    """Corre mientras viva la app (la lanza el lifespan, una por worker): recibe cada mensaje
    de notifications:user:* y se lo entrega a las conexiones de ESTE worker.

    Pub/sub no guarda nada: si un worker no está escuchando cuando se publica, ese mensaje
    se pierde para él. Por eso la notificación también está en la base."""
    # Se avisa una vez por caída de Redis, no una vez por segundo
    failing = False
    # Para siempre: solo termina cuando el lifespan cancela la tarea
    while True:
        try:
            # Una conexión aparte: en modo subscribe, no acepta otros comandos
            async with client.pubsub() as pubsub:
                # PSUBSCRIBE: un patrón, en vez de suscribirse canal por canal
                await pubsub.psubscribe(CHANNEL_PATTERN)
                logger.info("listening on %s", CHANNEL_PATTERN)
                failing = False
                # Cada mensaje, en cuanto llega
                async for message in pubsub.listen():
                    # Las confirmaciones (psubscribe) también pasan por aquí: solo pmessage
                    if message["type"] != "pmessage":
                        continue
                    # notifications:user:2 -> 2; y el JSON vuelve a ser dict
                    user_id = int(message["channel"].removeprefix(CHANNEL_PREFIX))
                    await manager.send_to_user(user_id, json.loads(message["data"]))
        # Redis se cayó (o no estaba): se espera y se vuelve a suscribir
        except RedisError as exc:
            # El aviso, solo la primera vez
            if not failing:
                logger.warning("pubsub listener lost redis: %s; retrying every second", exc)
                failing = True
            # Un segundo, y otra vuelta del while
            await asyncio.sleep(1)
