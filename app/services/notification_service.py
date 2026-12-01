# func para now(); AsyncSession para tipar la sesión
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

# El 404, los modelos y el repository
from app.exceptions import NotFoundError
from app.models import Notification, User
from app.repositories.notification_repository import NotificationRepository


class NotificationService:
    """Las notificaciones de quien hace el request: listarlas y marcarlas como leídas."""

    # La sesión (para el commit) y el repository
    def __init__(self, db: AsyncSession, notifications: NotificationRepository) -> None:
        self.db = db
        self.notifications = notifications

    # Una página de las tuyas, el total y cuántas siguen sin leer
    async def list_for(
        self, user: User, unread_only: bool, skip: int, limit: int
    ) -> tuple[list[Notification], int, int]:
        # Siempre filtradas por TU id: nunca las de otro
        items, total = await self.notifications.list_for_user(user.id, unread_only, skip, limit)
        # El contador de no leídas, aunque la página traiga todas
        unread = await self.notifications.count_unread(user.id)
        return items, total, unread

    async def mark_read(self, notification_id: int, user: User) -> Notification:
        """Marca una como leída. La de otro usuario es un 404, no un 403: la respuesta no
        confirma que existe (la misma regla que los borradores)."""
        # Busca la notificación: no existe o no es tuya, 404
        notification = await self.notifications.get(notification_id)
        if notification is None or notification.user_id != user.id:
            raise NotFoundError("La notificación", notification_id)
        # Ya leída: se queda con su fecha. Sin leer: la fecha la pone la base
        if notification.read_at is None:
            notification.read_at = func.now()
            await self.db.commit()
            # read_at era func.now(): se lee el valor que guardó PostgreSQL
            await self.db.refresh(notification, ["read_at"])
        # La notificación, con su actor ya cargado
        return notification
