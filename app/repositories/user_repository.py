# func para count(); select arma las consultas
from sqlalchemy import func, select
# El error de la base al violar un UNIQUE; la sesión async
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

# La traducción del UNIQUE a 409, y los modelos
from app.exceptions import raise_duplicate
from app.models import Post, User


class UserRepository:
    """Cómo se leen y se guardan los usuarios. Solo SQL: ni reglas de negocio ni commit."""

    # La sesión del request, compartida con los demás repositories
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # Por primary key: None si no existe
    async def get(self, user_id: int) -> User | None:
        return await self.db.get(User, user_id)

    # Por username: lo usa el login
    async def get_by_username(self, username: str) -> User | None:
        return await self.db.scalar(select(User).where(User.username == username))

    # Una página de usuarios, ordenada por id
    async def list(self, skip: int, limit: int) -> list[User]:
        stmt = select(User).order_by(User.id).offset(skip).limit(limit)
        return list((await self.db.scalars(stmt)).all())

    # Cuántos posts tiene el usuario: decide si se puede borrar
    async def count_posts(self, user_id: int) -> int:
        stmt = select(func.count()).select_from(Post).where(Post.author_id == user_id)
        return await self.db.scalar(stmt)

    # Lo agrega a la sesión y manda el INSERT con save
    async def add(self, user: User) -> User:
        self.db.add(user)
        await self.save(user)
        return user

    async def save(self, user: User) -> None:
        """Manda los cambios pendientes (flush). Un username o email repetido: DuplicateError."""
        # flush manda los cambios; el commit lo hace el service
        try:
            await self.db.flush()
        # Un username o email repetido se traduce a 409
        except IntegrityError as exc:
            raise_duplicate(exc)

    # Vuelve a leer la fila: trae el updated_at que calculó PostgreSQL
    async def refresh(self, user: User) -> None:
        await self.db.refresh(user)

    # Marca el borrado; el DELETE sale con el commit del service
    async def delete(self, user: User) -> None:
        await self.db.delete(user)
