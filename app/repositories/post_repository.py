# AsyncIterator para tipar el stream; Row es una fila de resultados
from collections.abc import AsyncIterator

# Select para tipar, func para count(), select para consultar
from sqlalchemy import Row, Select, func, or_, select
# El error de la base al violar un UNIQUE; la sesión async
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
# selectinload carga las relaciones en una consulta aparte
from sqlalchemy.orm import selectinload

# La traducción del UNIQUE a 409, y los modelos
from app.exceptions import raise_duplicate
# Post y Tag, y User para el JOIN del export
from app.models import Post, Tag, User


def post_query() -> Select[tuple[Post]]:
    """Un post siempre sale con su autor, su categoría y sus tags: lo pide PostResponse."""
    # Las tres relaciones, cargadas a propósito (en async no hay carga perezosa)
    return select(Post).options(
        selectinload(Post.author),
        selectinload(Post.category),
        selectinload(Post.tags),
    )


class PostRepository:
    # La sesión del request, compartida con los demás repositories
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # La página, y los filtros como argumentos opcionales
    async def list(
        self,
        skip: int,
        limit: int,
        status: str | None = None,
        category_id: int | None = None,
        tag: str | None = None,
        author_id: int | None = None,
        drafts_of: int | None = None,  # quién pide la lista: 0 = anónimo, None = admin
    ) -> tuple[list[Post], int]:
        """drafts_of: si viene, de los borradores solo entran los de ese autor (0 = ninguno)."""
        # Cada filtro que llega agrega una condición al WHERE
        conditions = []
        if status is not None:
            conditions.append(Post.status == status)
        # La categoría y el tag (por su slug, en minúsculas)
        if category_id is not None:
            conditions.append(Post.category_id == category_id)
        if tag is not None:
            conditions.append(Post.tags.any(Tag.slug == tag.lower()))  # EXISTS (...)
        # Y el autor
        if author_id is not None:
            conditions.append(Post.author_id == author_id)
        # Los publicados, más los borradores de drafts_of: el total también los descuenta
        if drafts_of is not None:
            conditions.append(or_(Post.status == "published", Post.author_id == drafts_of))

        # Dos consultas con los mismos filtros: el total y la página.
        total = await self.db.scalar(select(func.count()).select_from(Post).where(*conditions))
        # La página: mismos filtros, ordenada y recortada
        stmt = post_query().where(*conditions).order_by(Post.id).offset(skip).limit(limit)
        return list((await self.db.scalars(stmt)).all()), total

    async def get(self, post_id: int) -> Post | None:
        """El post con sus relaciones cargadas, listo para PostResponse."""
        # El post por id, con sus relaciones
        return await self.db.scalar(post_query().where(Post.id == post_id))

    async def add(self, post: Post) -> Post:
        # Lo agrega a la sesión y manda el INSERT con save
        self.db.add(post)
        await self.save(post)
        return post

    async def save(self, post: Post) -> None:
        """Manda los cambios pendientes (flush). Un slug repetido: DuplicateError."""
        # flush manda los cambios; el commit lo hace el service
        try:
            await self.db.flush()
        # Un slug repetido se traduce a 409
        except IntegrityError as exc:
            raise_duplicate(exc)

    async def delete(self, post: Post) -> None:
        # Marca el borrado; el DELETE sale con el commit del service
        await self.db.delete(post)

    async def stream_for_export(self, drafts_of: int | None) -> AsyncIterator[Row]:
        """Las filas del export, de a poco: un cursor del lado del servidor, no una lista."""
        # Solo las columnas del CSV, con el username del autor (un JOIN, sin objetos Post)
        stmt = (
            select(Post.id, Post.slug, Post.title, Post.status, Post.published_at,
                   User.username.label("author"))
            # posts JOIN users, por la foreign key author_id
            .join(Post.author)
            .order_by(Post.id)
            # PostgreSQL las manda de 100 en 100; Python nunca tiene todas a la vez
            .execution_options(yield_per=100)
        )
        # La misma regla de visibilidad que el listado: publicados + tus borradores
        if drafts_of is not None:
            stmt = stmt.where(or_(Post.status == "published", Post.author_id == drafts_of))
        # stream() abre el cursor; async for va pidiendo filas mientras se recorren
        result = await self.db.stream(stmt)
        async for row in result:
            yield row
