# AsyncSession para tipar la sesión; el 404
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions import NotFoundError
# Los modelos (Notification es nuevo) y las reglas de permisos
from app.models import Comment, Notification, Post, User
from app.permissions import can_view_post, ensure_owner_or_admin
# Los repositories de comentarios y posts, y los schemas
from app.repositories.comment_repository import CommentRepository
# Las notificaciones se guardan en la misma sesión que el comentario
from app.repositories.notification_repository import NotificationRepository
from app.repositories.post_repository import PostRepository
from app.schemas.comment import CommentCreate, CommentUpdate


class CommentService:
    # Recibe la sesión y los repositories (los arma get_comment_service)
    def __init__(
        self,
        db: AsyncSession,
        # Comentarios y posts, como en la Week 9
        comments: CommentRepository,
        posts: PostRepository,
        # El repository nuevo: el de las notificaciones
        notifications: NotificationRepository,
    ) -> None:
        # Se guardan para los métodos de abajo
        self.db = db
        self.comments = comments
        # Y el nuevo, junto a los demás
        self.posts = posts
        self.notifications = notifications

    async def list_for_post(self, post_id: int, viewer: User | None) -> list[Comment]:
        # Si no puedes ver el post, tampoco sus comentarios (404)
        await self._require_visible_post(post_id, viewer)
        return await self.comments.list_for_post(post_id)

    async def get_by_id(self, comment_id: int) -> Comment:
        # Busca el comentario: 404 si no existe
        comment = await self.comments.get(comment_id)
        if comment is None:
            raise NotFoundError("El comentario", comment_id)
        # Existe: se devuelve
        return comment

    async def create(
        self, post_id: int, data: CommentCreate, author: User
    ) -> tuple[Comment, Notification | None]:
        """Guarda el comentario y, si el post es de otro, la notificación para su autor.

        Los dos INSERT van en la MISMA transacción: nunca queda un comentario sin su aviso,
        ni un aviso de un comentario que no se guardó.
        """
        # Solo se comenta un post que puedes ver; lo necesitamos para saber su autor
        post = await self._require_visible_post(post_id, author)
        # El autor sale del token (author), nunca del body.
        comment = await self.comments.add(
            Comment(post_id=post_id, user_id=author.id, **data.model_dump())
        )
        # Comentar tu propio post no te notifica: solo cuando comenta otro
        notification = None
        if post.author_id != author.id:
            # A quién le llega, quién la causa, y de qué post y comentario habla
            notification = await self.notifications.add(Notification(
                user_id=post.author_id, actor_id=author.id,
                post_id=post.id, comment_id=comment.id, kind="new_comment",
            ))
        # Un solo commit para los dos INSERT
        await self.db.commit()
        # La notificación recargada, con su actor: el router la manda tal cual
        if notification is not None:
            notification = await self.notifications.get(notification.id)
        # El comentario recargado y la notificación (o None)
        return await self.get_by_id(comment.id), notification

    async def update(self, comment_id: int, data: CommentUpdate, current_user: User) -> Comment:
        # Primero el comentario (404), después la propiedad (403)
        comment = await self.get_by_id(comment_id)
        ensure_owner_or_admin(comment.user_id, current_user, "este comentario")
        # Solo cambia el texto
        comment.content = data.content
        await self.db.commit()  # updated_at = now(): el onupdate del TimestampMixin
        # Lee el updated_at que puso la base
        await self.comments.refresh_updated_at(comment)
        return comment

    async def delete(self, comment_id: int, current_user: User) -> None:
        # Primero el comentario (404), después la propiedad (403)
        comment = await self.get_by_id(comment_id)
        ensure_owner_or_admin(comment.user_id, current_user, "este comentario")
        # Borra y confirma
        await self.comments.delete(comment)
        await self.db.commit()

    async def _require_visible_post(self, post_id: int, viewer: User | None) -> Post:
        # El post existe y quien pregunta lo puede ver; si no, 404
        post = await self.posts.get(post_id)
        if post is None or not can_view_post(post, viewer):
            raise NotFoundError("El post", post_id)
        # Visible: se devuelve (create necesita saber quién es su autor)
        return post
