# datetime para created_at; TYPE_CHECKING para el import de Post
from datetime import datetime
from typing import TYPE_CHECKING

# Column y Table para la tabla puente; el resto, para el modelo Tag
from sqlalchemy import Column, ForeignKey, Identity, Index, String, Table, func
# Mapped y mapped_column declaran columnas; relationship, relaciones
from sqlalchemy.orm import Mapped, mapped_column, relationship

# La base declarativa (sin el mixin: esta tabla no tiene updated_at)
from app.models.base import Base

# Solo para el revisor de tipos: evita el import circular
if TYPE_CHECKING:
    from app.models.post import Post

# La tabla puente no es un modelo: no tiene id ni datos propios, solo el vínculo.
post_tags = Table(
    "post_tags",
    Base.metadata,
    # Las dos foreign keys forman la primary key: un tag no se repite en un post
    Column("post_id", ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    # El índice de la Week 7. post_id no lo necesita: la primary key empieza con él.
    Index("idx_post_tags_tag_id", "tag_id"),
)


# El modelo de la tabla tags
class Tag(Base):
    __tablename__ = "tags"

    # id generado por PostgreSQL; name y slug únicos
    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    slug: Mapped[str] = mapped_column(String(50), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    # Los posts del tag, a través de la tabla puente
    posts: Mapped[list["Post"]] = relationship(
        secondary=post_tags, back_populates="tags", passive_deletes=True, order_by="Post.id"
    )

    # Una representación corta para depurar
    def __repr__(self) -> str:
        return f"Tag(id={self.id}, slug={self.slug!r})"
