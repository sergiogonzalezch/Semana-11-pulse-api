# select arma las consultas; la sesión async; selectinload carga el autor
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

# El modelo Comment
from app.models import Comment


class CommentRepository:
    # La sesión del request, compartida con los demás repositories
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # Los comentarios de un post, con su autor, del más viejo al más nuevo
    async def list_for_post(self, post_id: int) -> list[Comment]:
        stmt = (
            select(Comment)
            .where(Comment.post_id == post_id)
            .options(selectinload(Comment.author))
            .order_by(Comment.id)
        )
        # Una lista de objetos Comment
        return list((await self.db.scalars(stmt)).all())

    # Un comentario por id, con su autor cargado
    async def get(self, comment_id: int) -> Comment | None:
        stmt = select(Comment).where(Comment.id == comment_id).options(selectinload(Comment.author))
        # None si no existe
        return await self.db.scalar(stmt)

    # Lo agrega a la sesión y manda el INSERT
    async def add(self, comment: Comment) -> Comment:
        self.db.add(comment)
        await self.db.flush()
        # Con su id ya asignado
        return comment

    # Lee solo updated_at: el valor que puso la base en el UPDATE
    async def refresh_updated_at(self, comment: Comment) -> None:
        await self.db.refresh(comment, ["updated_at"])

    # Marca el borrado; el DELETE sale con el commit del service
    async def delete(self, comment: Comment) -> None:
        await self.db.delete(comment)
