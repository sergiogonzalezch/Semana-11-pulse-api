# func para count(); select arma las consultas; la sesión async; selectinload carga el actor
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

# El modelo Notification
from app.models import Notification


class NotificationRepository:
    """Cómo se leen y se guardan las notificaciones. Solo SQL: ni reglas ni commit."""

    # La sesión del request (o la de una tarea), compartida con los demás repositories
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # Lo agrega a la sesión y manda el INSERT: después del flush ya tiene id
    async def add(self, notification: Notification) -> Notification:
        self.db.add(notification)
        await self.db.flush()
        return notification

    # Una por id, con su actor cargado (NotificationResponse lo pide)
    async def get(self, notification_id: int) -> Notification | None:
        stmt = (
            # La notificación por su id...
            select(Notification)
            .where(Notification.id == notification_id)
            # ...y su actor en una consulta aparte (en async no hay carga perezosa)
            .options(selectinload(Notification.actor))
        )
        # None si no existe
        return await self.db.scalar(stmt)

    # Las de un usuario, de la más nueva a la más vieja, y el total que cumple el filtro
    async def list_for_user(
        self, user_id: int, unread_only: bool, skip: int, limit: int
    ) -> tuple[list[Notification], int]:
        # Siempre las del usuario; con unread_only, solo las que no tienen read_at
        conditions = [Notification.user_id == user_id]
        if unread_only:
            conditions.append(Notification.read_at.is_(None))
        # El total con los mismos filtros, y la página ordenada y recortada
        total = await self.db.scalar(
            select(func.count()).select_from(Notification).where(*conditions)
        )
        stmt = (
            # Las mismas condiciones, con el actor de cada una
            select(Notification)
            .where(*conditions)
            .options(selectinload(Notification.actor))
            # La más nueva primero; el id desempata dos del mismo instante
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            # La página que pidió el cliente
            .offset(skip)
            .limit(limit)
        )
        # La página como lista, y el total
        return list((await self.db.scalars(stmt)).all()), total

    # Cuántas tiene sin leer: lo que dice el WebSocket al conectarse
    async def count_unread(self, user_id: int) -> int:
        # SELECT count(*) ... WHERE user_id = :id AND read_at IS NULL
        stmt = select(func.count()).select_from(Notification).where(
            Notification.user_id == user_id, Notification.read_at.is_(None)
        )
        # count() nunca es None: siempre devuelve un número
        return await self.db.scalar(stmt)
