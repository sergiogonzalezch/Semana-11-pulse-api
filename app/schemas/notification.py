# datetime para las fechas; Literal para el tipo de aviso
from datetime import datetime
from typing import Literal

# Los modelos de Pydantic, su configuración y los campos calculados
from pydantic import BaseModel, ConfigDict, computed_field

# El autor resumido: id y username
from app.schemas.user import UserSummary


class NotificationResponse(BaseModel):
    """Lo que la API devuelve de una notificación, por HTTP y por el WebSocket."""

    # Se arma desde el modelo Notification, con actor ya cargado
    model_config = ConfigDict(from_attributes=True)

    # El aviso, su tipo y de qué post y comentario habla
    id: int
    kind: Literal["new_comment"]
    post_id: int
    comment_id: int
    # Quién lo causó, y cuándo se leyó (None: sin leer)
    actor: UserSummary
    read_at: datetime | None
    created_at: datetime

    # Un campo calculado: sale en el JSON aunque no sea una columna
    @computed_field
    @property
    def message(self) -> str:
        # El texto listo para mostrar en la pantalla
        return f"{self.actor.username} comentó tu post {self.post_id}"


class NotificationPage(BaseModel):
    """Una página de notificaciones: las de la página, el total y cuántas siguen sin leer."""

    # La página, cuántas cumplen el filtro y cuántas no se han leído
    items: list[NotificationResponse]
    total: int
    unread: int
    # Lo que pidió el cliente
    skip: int
    limit: int
