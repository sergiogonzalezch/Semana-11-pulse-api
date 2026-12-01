# func para count(); select arma las consultas
from sqlalchemy import func, select
# El error de la base al violar un UNIQUE; la sesión async
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

# La traducción del UNIQUE a 409, y los modelos
from app.exceptions import raise_duplicate
from app.models import Category, Post


class CategoryRepository:
    # La sesión del request, compartida con los demás repositories
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # Por primary key: None si no existe
    async def get(self, category_id: int) -> Category | None:
        return await self.db.get(Category, category_id)

    async def list_with_post_counts(self) -> list[tuple[Category, int]]:
        # Una sola consulta: LEFT JOIN + GROUP BY, como la Q12 de la Week 7.
        stmt = (
            select(Category, func.count(Post.id))
            .outerjoin(Category.posts)
            .group_by(Category.id)
            .order_by(Category.id)
        )
        # Cada fila es (categoría, conteo)
        return [(category, count) for category, count in (await self.db.execute(stmt)).all()]

    # Cuántos posts tiene una categoría
    async def count_posts(self, category_id: int) -> int:
        stmt = select(func.count()).select_from(Post).where(Post.category_id == category_id)
        return await self.db.scalar(stmt)

    # Lo agrega a la sesión y manda el INSERT
    async def add(self, category: Category) -> Category:
        self.db.add(category)
        # Un name o slug repetido se traduce a 409
        try:
            await self.db.flush()
        except IntegrityError as exc:
            raise_duplicate(exc)
        # Con su id ya asignado
        return category

    # Marca el borrado; el DELETE sale con el commit del service
    async def delete(self, category: Category) -> None:
        await self.db.delete(category)
