# La sesión, para el commit
from sqlalchemy.ext.asyncio import AsyncSession

# El caché y sus patrones (Week 11)
from app.cache import POSTS_LIST_PATTERN, POSTS_PATTERN, Cache
# El 404, el modelo, el repository y los schemas
from app.exceptions import NotFoundError
from app.models import Category
from app.repositories.category_repository import CategoryRepository
from app.schemas.category import CategoryCreate, CategoryResponse


class CategoryService:
    # La sesión del request, el repository que la usa y el caché
    def __init__(self, db: AsyncSession, categories: CategoryRepository, cache: Cache) -> None:
        self.db = db
        self.categories = categories
        # El caché, para invalidar los posts al borrar una categoría
        self.cache = cache

    async def list_all(self) -> list[CategoryResponse]:
        # Las categorías con su conteo, en una sola consulta
        rows = await self.categories.list_with_post_counts()
        # Cada fila se convierte en la respuesta
        return [self.to_response(category, post_count) for category, post_count in rows]

    async def get_by_id(self, category_id: int) -> Category:
        # Busca la categoría: 404 si no existe
        category = await self.categories.get(category_id)
        if category is None:
            raise NotFoundError("La categoría", category_id)
        # Existe: se devuelve
        return category

    async def get_response(self, category_id: int) -> CategoryResponse:
        # La categoría (404 si no existe) con su conteo de posts
        category = await self.get_by_id(category_id)
        return self.to_response(category, await self.categories.count_posts(category_id))

    async def create(self, data: CategoryCreate) -> CategoryResponse:
        # El INSERT (un repetido sale como 409) y el commit
        category = await self.categories.add(Category(**data.model_dump()))
        await self.db.commit()
        # Una categoría nueva no tiene posts
        return self.to_response(category, 0)

    async def delete(self, category_id: int) -> None:
        # Busca la categoría: 404 si no existe
        category = await self.get_by_id(category_id)
        # Sus posts sobreviven sin categoría: ON DELETE SET NULL (decisión de la Week 7).
        await self.categories.delete(category)
        # Confirma el DELETE
        await self.db.commit()
        # Invalidate on event: los posts de esta categoría ahora tienen category = null, y su
        # copia en el caché todavía la muestra. No sabemos cuáles están cacheados: fuera todos.
        await self.cache.delete_pattern(POSTS_PATTERN)
        await self.cache.delete_pattern(POSTS_LIST_PATTERN)

    # Arma la respuesta desde el modelo y el conteo
    @staticmethod
    def to_response(category: Category, post_count: int) -> CategoryResponse:
        return CategoryResponse(
            # Los campos de la categoría, más post_count
            id=category.id,
            name=category.name,
            slug=category.slug,
            description=category.description,
            created_at=category.created_at,
            post_count=post_count,
        )
