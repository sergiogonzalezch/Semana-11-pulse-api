# datetime para las fechas; TYPE_CHECKING para el import de User
from datetime import datetime
from typing import TYPE_CHECKING

# Las piezas de columna, de constraint y de índice, y now()
from sqlalchemy import CheckConstraint, ForeignKey, Identity, Index, String, func, text
# Mapped y mapped_column declaran columnas; relationship, la relación con quien la causó
from sqlalchemy.orm import Mapped, mapped_column, relationship

# La base declarativa (sin el mixin: una notificación no se edita, solo se marca leída)
from app.models.base import Base

# Solo para el revisor de tipos: evita el import circular
if TYPE_CHECKING:
    from app.models.user import User


class Notification(Base):
    """Un aviso para un usuario: "alguien comentó tu post". Se guarda aunque nadie esté
    conectado, así quien estaba offline lo lee después con GET /notifications."""

    # El nombre de la tabla en PostgreSQL
    __tablename__ = "notifications"
    __table_args__ = (
        # Hoy hay un solo tipo; uno nuevo se agrega aquí y con una migración
        CheckConstraint("kind IN ('new_comment')", name="kind"),
        # La consulta de siempre: las de un usuario, de la más nueva a la más vieja
        Index("idx_notifications_user_id_created_at", "user_id", text("created_at DESC")),
    )

    # id generado por PostgreSQL
    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    # A quién le llega, y quién la causó (el que comentó). Borrar a cualquiera la borra.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # El post y el comentario de los que habla: si se borran, el aviso ya no sirve
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"))
    comment_id: Mapped[int] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"))
    # El tipo de aviso: el CHECK de arriba dice cuáles valen
    kind: Mapped[str] = mapped_column(String(30))
    # NULL = sin leer; con fecha = leída
    read_at: Mapped[datetime | None]
    # Cuándo se creó; la fecha la pone la base
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    # Dos foreign keys a users: foreign_keys dice cuál usa esta relación
    actor: Mapped["User"] = relationship(foreign_keys=[actor_id])

    # Una representación corta para depurar
    def __repr__(self) -> str:
        return f"Notification(id={self.id}, user_id={self.user_id}, kind={self.kind!r})"
