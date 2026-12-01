# datetime para las fechas; TYPE_CHECKING para el import de User
from datetime import datetime
from typing import TYPE_CHECKING

# Las piezas de columna: FK, identidad, índice, tipo y now()
from sqlalchemy import ForeignKey, Identity, Index, String, func
# Mapped y mapped_column declaran columnas; relationship, la relación
from sqlalchemy.orm import Mapped, mapped_column, relationship

# La base declarativa (sin el mixin: esta tabla no tiene updated_at)
from app.models.base import Base

# Solo para el revisor de tipos: evita el import circular
if TYPE_CHECKING:
    from app.models.user import User


class RefreshToken(Base):
    """Un refresh token emitido. Se guarda su jti, no el token: con la tabla sola no se
    puede fabricar ni reutilizar ningún token (la firma necesita la clave del .env)."""

    # El nombre de la tabla en PostgreSQL
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        # Para revocar todos los de un usuario (logout en todos lados, reuso detectado).
        Index("idx_refresh_tokens_user_id", "user_id"),
    )

    # id generado por PostgreSQL
    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    # Borrar al usuario borra sus tokens (ON DELETE CASCADE)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # El jti del token, único: es lo que se busca y se revoca
    jti: Mapped[str] = mapped_column(String(64), unique=True)
    # Cuándo vence, igual que el exp del token
    expires_at: Mapped[datetime]
    # NULL = vigente. Con fecha = revocado (por uso, por logout o por reuso detectado).
    revoked_at: Mapped[datetime | None]
    # Cuándo se emitió; la fecha la pone la base
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    # El lado del token de la relación con User
    user: Mapped["User"] = relationship(back_populates="refresh_tokens")

    # Una representación corta para depurar, sin el jti
    def __repr__(self) -> str:
        revoked = self.revoked_at is not None
        return f"RefreshToken(id={self.id}, user_id={self.user_id}, revoked={revoked})"
