# Para importar Post y User solo al revisar tipos
from typing import TYPE_CHECKING

# Las piezas de columna y de índice
from sqlalchemy import ForeignKey, Identity, Index, Text
# Mapped y mapped_column declaran columnas; relationship, relaciones
from sqlalchemy.orm import Mapped, mapped_column, relationship

# La base declarativa y las columnas created_at/updated_at
from app.models.base import Base, TimestampMixin

# Estos imports no corren en ejecución: solo los ve el revisor de tipos
if TYPE_CHECKING:
    from app.models.post import Post
    from app.models.user import User


# El modelo de la tabla comments, con sus timestamps
class Comment(TimestampMixin, Base):
    __tablename__ = "comments"
    # Los dos índices de la Week 7: por post y por usuario
    __table_args__ = (
        Index("idx_comments_post_id", "post_id"),
        Index("idx_comments_user_id", "user_id"),
    )

    # id generado por PostgreSQL, y el texto del comentario
    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    content: Mapped[str] = mapped_column(Text)
    # El post y el autor: si se borra cualquiera de los dos, el comentario se va
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # created_at y updated_at vienen del TimestampMixin. updated_at llegó con la
    # migración "add updated_at to comments" (cápsula 05).

    post: Mapped["Post"] = relationship(back_populates="comments")
    # La columna se llama user_id, pero la relación se llama author: se lee mejor.
    author: Mapped["User"] = relationship(back_populates="comments")

    # Una representación corta para depurar
    def __repr__(self) -> str:
        return f"Comment(id={self.id}, post_id={self.post_id}, user_id={self.user_id})"
