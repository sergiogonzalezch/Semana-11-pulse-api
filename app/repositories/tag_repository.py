# select arma la consulta; la sesión async
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# El modelo Tag
from app.models import Tag


class TagRepository:
    # La sesión del request, compartida con los demás repositories
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def by_slugs(self, slugs: list[str]) -> list[Tag]:
        """Los tags que existen de esa lista, ordenados por id (el orden de Post.tags)."""
        # Sin slugs no hay nada que buscar
        if not slugs:
            return []
        # Un solo SELECT con IN (...): los que existen
        stmt = select(Tag).where(Tag.slug.in_(slugs)).order_by(Tag.id)
        return list((await self.db.scalars(stmt)).all())
