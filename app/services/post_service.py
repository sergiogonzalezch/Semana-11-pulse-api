# csv e io arman cada línea del CSV; Path y AsyncIterator para los tipos
import csv
import io
from collections.abc import AsyncIterator
from pathlib import Path

# UploadFile: el archivo que llega en el formulario
from fastapi import UploadFile
# func para now(); AsyncSession para tipar la sesión
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

# El caché y su key, y los TTL de Settings (Week 11)
from app.cache import BYPASS, POSTS_LIST_PATTERN, Cache, post_key, posts_list_key
from app.config import settings
# El 404, los modelos y las reglas de permisos
from app.exceptions import NotFoundError
from app.models import Post, Tag, User
from app.permissions import can_view_post, ensure_owner_or_admin
# Los tres repositories que usa el service
from app.repositories.category_repository import CategoryRepository
from app.repositories.post_repository import PostRepository
from app.repositories.tag_repository import TagRepository
# Los schemas de posts (las respuestas, para serializar al caché) y el Enum de roles
from app.schemas.post import PostCreate, PostPage, PostResponse, PostStatus, PostUpdate
from app.schemas.user import UserRole
# Guardar, ubicar y borrar las imágenes en disco
from app.storage import delete_image, image_path, save_image


class PostService:
    """Las reglas de los posts. Usa tres repositories, todos con la MISMA sesión, y el caché."""

    # Recibe la sesión, los repositories y el caché (los arma get_post_service)
    def __init__(
        self,
        # La sesión y los tres repositories que la usan
        db: AsyncSession,
        posts: PostRepository,
        categories: CategoryRepository,
        tags: TagRepository,
        # Y el caché, que comparten todos los requests
        cache: Cache,
    ) -> None:
        # Se guardan para los métodos de abajo
        self.db = db
        self.posts = posts
        self.categories = categories
        self.tags = tags
        # El caché: para leer (list_json, get_visible_json) y para invalidar
        self.cache = cache

    # Los argumentos de la página, quién mira y los filtros
    async def list_all(
        self,
        skip: int,
        limit: int,
        viewer: User | None,
        status: PostStatus | None = None,
        category_id: int | None = None,
        tag: str | None = None,
        author_id: int | None = None,
    ) -> tuple[list[Post], int]:
        # Los borradores de otros no existen para ti: el filtro va en la consulta, así el
        # total de la página también los descuenta. Un admin ve todo.
        if viewer is not None and viewer.role == UserRole.ADMIN:
            visible_to = None
        else:
            # Anónimo: 0 (ningún autor tiene id 0); con sesión, su propio id
            visible_to = viewer.id if viewer is not None else 0
        # El repository arma la consulta con ese filtro
        return await self.posts.list(
            skip, limit,
            status=status.value if status else None,
            category_id=category_id, tag=tag, author_id=author_id,
            drafts_of=visible_to,
        )

    async def list_json(
        self,
        # La página, quién mira y los filtros: lo mismo que recibe list_all
        skip: int,
        limit: int,
        viewer: User | None,
        status: PostStatus | None = None,
        category_id: int | None = None,
        tag: str | None = None,
        author_id: int | None = None,
    ) -> tuple[str, str]:
        """Una página de posts como JSON, y de dónde salió (el header X-Cache)."""

        # Lo que se hace si no está en Redis: la consulta de siempre, serializada
        async def fetch() -> tuple[str, bool]:
            # Las mismas reglas de visibilidad de siempre
            items, total = await self.list_all(
                skip, limit, viewer,
                status=status, category_id=category_id, tag=tag, author_id=author_id,
            )
            # La página completa, como la devolvía la ruta
            page = PostPage(items=items, total=total, skip=skip, limit=limit)
            # Solo la vista anónima es igual para todos: se puede cachear
            return page.model_dump_json(), viewer is None

        # Con sesión, la lista incluye tus borradores: es tuya, ni se busca en el caché
        if viewer is not None:
            # Directo a la base, y X-Cache: BYPASS
            body, _ = await fetch()
            return body, BYPASS
        # Anónimo: una key por página y filtros (el tag, en minúsculas, como lo busca la base)
        key = posts_list_key(skip, limit, status.value if status else None, category_id,
                             tag.lower() if tag else None, author_id)
        return await self.cache.get_or_set(key, settings.cache_ttl_post_list, fetch)

    async def get_visible_json(self, post_id: int, viewer: User | None) -> tuple[str, str]:
        """El post como JSON, y de dónde salió. Solo se cachea un post publicado: lo ve
        cualquiera, así que la misma copia sirve para todos."""

        # Si no está en Redis: la base, con las reglas de siempre (404 si no lo puedes ver)
        async def fetch() -> tuple[str, bool]:
            post = await self.get_visible(post_id, viewer)
            body = PostResponse.model_validate(post).model_dump_json()
            # Un borrador es solo de su autor (y de los admins): no va al caché compartido
            return body, post.status == PostStatus.PUBLISHED

        # Cache-aside, con el TTL de un post
        return await self.cache.get_or_set(post_key(post_id), settings.cache_ttl_post, fetch)

    async def get_visible(self, post_id: int, viewer: User | None) -> Post:
        """El post, si quien pregunta puede verlo. Un borrador ajeno es un 404, no un 403:
        la respuesta no confirma que existe."""
        # Lee el post y revisa si quien pregunta lo puede ver
        post = await self.posts.get(post_id)
        if post is None or not can_view_post(post, viewer):
            raise NotFoundError("El post", post_id)
        # Visible: se devuelve
        return post

    async def create(self, data: PostCreate, author: User) -> Post:
        # La categoría y los tags tienen que existir (404 si no)
        await self._require_category(data.category_id)
        tags = await self._require_tags(data.tags)

        # El autor sale del token (author), nunca del body.
        post = Post(
            **data.model_dump(mode="json", exclude={"tags"}), author_id=author.id, tags=tags
        )
        # Publicado de entrada: la fecha la pone la base
        if data.status == PostStatus.PUBLISHED:
            post.published_at = func.now()
        # Guarda, confirma y devuelve el post recargado
        await self.posts.add(post)
        await self.db.commit()
        # Un post nuevo cambia las listas (si está publicado, aparece en la vista anónima)
        await self.cache.delete_pattern(POSTS_LIST_PATTERN)
        return await self.get_visible(post.id, author)

    async def update(self, post_id: int, data: PostUpdate, current_user: User) -> Post:
        # Primero el post visible (404), después la propiedad (403)
        post = await self.get_visible(post_id, current_user)
        ensure_owner_or_admin(post.author_id, current_user, "este post")
        # Solo los campos que llegaron en el body
        changes = data.model_dump(mode="json", exclude_unset=True)

        # La categoría y los tags nuevos tienen que existir
        await self._require_category(changes.get("category_id"))
        if "tags" in changes:
            post.tags = await self._require_tags(changes.pop("tags"))

        # La regla de la Week 7: publicado con fecha, borrador sin fecha.
        new_status = changes.get("status", post.status)
        if new_status == PostStatus.PUBLISHED and post.published_at is None:
            post.published_at = func.now()
        elif new_status == PostStatus.DRAFT:
            post.published_at = None

        # Aplica cada cambio, guarda y confirma
        for field, value in changes.items():
            setattr(post, field, value)
        await self.posts.save(post)
        await self.db.commit()
        # Invalidate on write: DESPUÉS del commit, el post y las listas salen del caché
        await self.invalidate(post_id)
        # Devuelve el post recargado
        return await self.get_visible(post_id, current_user)

    async def delete(self, post_id: int, current_user: User) -> None:
        # Primero el post visible (404), después la propiedad (403)
        post = await self.get_visible(post_id, current_user)
        ensure_owner_or_admin(post.author_id, current_user, "este post")
        await self.posts.delete(post)  # comentarios y post_tags: ON DELETE CASCADE
        # Confirma el DELETE
        await self.db.commit()
        # Fuera del caché: si no, GET seguiría devolviendo un post que ya no existe
        await self.invalidate(post_id)
        # La fila ya no existe: su imagen en disco tampoco sirve
        if post.image_filename:
            delete_image(post.image_filename)

    async def set_image(self, post_id: int, file: UploadFile, current_user: User) -> Post:
        """Guarda la imagen nueva del post y borra la anterior. Solo el autor o un admin."""
        # Primero el post visible (404), después la propiedad (403), y al final el archivo
        post = await self.get_visible(post_id, current_user)
        ensure_owner_or_admin(post.author_id, current_user, "este post")
        filename = await save_image(file)  # 415 o 413 si no sirve
        # La anterior se recuerda para borrarla cuando la nueva ya esté guardada
        previous = post.image_filename
        post.image_filename = filename
        try:
            await self.posts.save(post)
            await self.db.commit()
        # Si la base falla, el archivo nuevo quedaría huérfano: se borra
        except Exception:
            delete_image(filename)
            raise
        # El commit pasó: ahora sí, fuera la vieja
        if previous:
            delete_image(previous)
        # El image_url del post cambió: su copia en el caché ya no sirve
        await self.invalidate(post_id)
        # El post recargado, con su image_url
        return await self.get_visible(post_id, current_user)

    async def get_image_path(self, post_id: int, viewer: User | None) -> Path:
        # La imagen de un borrador ajeno tampoco se ve (404)
        post = await self.get_visible(post_id, viewer)
        # Un post sin imagen: 404
        if post.image_filename is None:
            raise NotFoundError("La imagen del post", post_id)
        return image_path(post.image_filename)

    async def export_csv(self, viewer: User | None) -> AsyncIterator[str]:
        """El CSV de los posts que puedes ver, línea por línea: un async generator."""
        # La misma visibilidad que list_all: admin todo, los demás publicados + los suyos
        if viewer is not None and viewer.role == UserRole.ADMIN:
            drafts_of = None
        else:
            drafts_of = viewer.id if viewer is not None else 0
        # csv.writer pone comillas donde hacen falta (un título con comas)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        # El encabezado es la primera línea que sale
        writer.writerow(["id", "slug", "title", "status", "published_at", "author"])
        # Cada fila se escribe en el buffer, se entrega y el buffer se vacía
        async for row in self.posts.stream_for_export(drafts_of):
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
            # La fecha en ISO 8601; un borrador no tiene
            published = row.published_at.isoformat() if row.published_at else ""
            writer.writerow([row.id, row.slug, row.title, row.status, published, row.author])
        # La última fila que quedó en el buffer
        yield buffer.getvalue()

    async def invalidate(self, post_id: int) -> None:
        """Saca el post y TODAS las listas del caché. Las listas se borran todas: saber en
        cuáles páginas y filtros aparece el post costaría más que reconstruirlas."""
        # El post, si estaba
        await self.cache.delete(post_key(post_id))
        # Y todas las páginas de la lista, con SCAN
        await self.cache.delete_pattern(POSTS_LIST_PATTERN)

    async def _require_category(self, category_id: int | None) -> None:
        # Una categoría que no existe: 404
        if category_id is not None and await self.categories.get(category_id) is None:
            raise NotFoundError("La categoría", category_id)

    async def _require_tags(self, slugs: list[str]) -> list[Tag]:
        # Los tags que existen de esa lista
        tags = await self.tags.by_slugs(slugs)
        found = {tag.slug for tag in tags}
        # Cualquier slug que falte es un 404 con su nombre
        for slug in slugs:
            if slug not in found:
                raise NotFoundError("El tag", slug)
        # Todos existen: se devuelven
        return tags
