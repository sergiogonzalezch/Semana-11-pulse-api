# datetime para el vencimiento; las piezas de SQLAlchemy
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

# El modelo de la tabla
from app.models import RefreshToken


class RefreshTokenRepository:
    # La sesión del request, compartida con los demás repositories
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # Guarda el jti y el vencimiento de un token nuevo
    async def add(self, user_id: int, jti: str, expires_at: datetime) -> None:
        self.db.add(RefreshToken(user_id=user_id, jti=jti, expires_at=expires_at))  # se guarda el jti, no el token
        # flush manda el INSERT; el commit lo hace el service
        await self.db.flush()

    # Busca un token por su jti
    async def get(self, jti: str) -> RefreshToken | None:
        return await self.db.scalar(select(RefreshToken).where(RefreshToken.jti == jti))

    async def revoke(self, jti: str) -> bool:
        """Revoca el token si todavía estaba vigente. True si lo revocó esta llamada.

        Comprobar y revocar en UNA sentencia: si dos requests llegan a la vez con el mismo
        token, PostgreSQL deja pasar el UPDATE de uno solo; el otro encuentra revoked_at
        ya puesto y actualiza 0 filas. Con un SELECT y después un UPDATE, pasarían los dos.
        """
        # UPDATE ... WHERE jti = ... AND revoked_at IS NULL
        result = await self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.jti == jti, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=func.now())
        )
        # Una fila: la revocó esta llamada; cero: ya estaba revocado o no existe
        return result.rowcount == 1

    async def revoke_all_for_user(self, user_id: int) -> int:
        """Revoca todos los tokens vigentes del usuario. Devuelve cuántos."""
        # El mismo UPDATE, por usuario
        result = await self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=func.now())
        )
        # Cuántos estaban vigentes
        return result.rowcount
