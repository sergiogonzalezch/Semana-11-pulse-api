# datetime para published_at; TYPE_CHECKING para los imports de tipos
from datetime import datetime
from typing import TYPE_CHECKING

# Las piezas de columna, de constraint y de índice
from sqlalchemy import CheckConstraint, ForeignKey, Identity, Index, String, Text, text
# Mapped y mapped_column declaran columnas; relationship, relaciones
from sqlalchemy.orm import Mapped, mapped_column, relationship

# La base declarativa con created_at/updated_at, y la tabla puente de los tags
from app.models.base import Base, TimestampMixin
from app.models.tag import post_tags

# Estos imports no corren en ejecución: solo los ve el revisor de tipos
if TYPE_CHECKING:
    from app.models.category import Category
    from app.models.comment import Comment
    from app.models.tag import Tag
    from app.models.user import User


# El modelo de la tabla posts, con sus timestamps
class Post(TimestampMixin, Base):
    __tablename__ = "posts"
    __table_args__ = (
        # Los dos estados posibles: se llama posts_status_check
        CheckConstraint("status IN ('draft', 'published')", name="status"),
        # Un post publicado siempre tiene fecha de publicación; un borrador nunca.
        CheckConstraint(
            "(status = 'published' AND published_at IS NOT NULL)"
            " OR (status = 'draft' AND published_at IS NULL)",
            name="status_published_at",
        ),
        # Los tres índices de posts que dejó 04-indexes.sql, con su nombre y su forma.
        Index("idx_posts_author_id", "author_id"),
        Index("idx_posts_status_published_at", "status", text("published_at DESC")),
        Index(
            "idx_posts_drafts_updated_at",
            text("updated_at DESC"),
            postgresql_where=text("status = 'draft'"),
        ),
    )

    # id generado por PostgreSQL; el slug no se repite
    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(200), unique=True)
    # El texto, un resumen opcional y el estado (borrador por default)
    content: Mapped[str] = mapped_column(Text)
    excerpt: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), server_default="draft")
    # Sin fecha mientras sea borrador
    published_at: Mapped[datetime | None]
    # El autor (se borra con él) y la categoría (queda en NULL si se borra)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    # El nombre del archivo de su imagen en var/uploads (un uuid + .jpg/.png), o NULL.
    # En la base va el nombre, nunca los bytes: el archivo vive en disco.
    image_filename: Mapped[str | None] = mapped_column(String(64))

    # Las relaciones con su autor y su categoría
    author: Mapped["User"] = relationship(back_populates="posts")
    category: Mapped["Category | None"] = relationship(back_populates="posts")
    # Muchos a muchos: secondary es la tabla puente. El ORM inserta y borra sus filas.
    # order_by: sin él, las listas salen en el orden en que PostgreSQL las encuentre.
    tags: Mapped[list["Tag"]] = relationship(
        secondary=post_tags, back_populates="posts", passive_deletes=True, order_by="Tag.id"
    )
    # Sus comentarios: los borra PostgreSQL (ON DELETE CASCADE)
    comments: Mapped[list["Comment"]] = relationship(
        back_populates="post", cascade="all, delete-orphan", passive_deletes=True,
        order_by="Comment.id",
    )

    # Una representación corta para depurar
    def __repr__(self) -> str:
        return f"Post(id={self.id}, slug={self.slug!r}, status={self.status!r})"
