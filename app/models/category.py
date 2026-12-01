# datetime para created_at; TYPE_CHECKING para el import de Post
from datetime import datetime
from typing import TYPE_CHECKING

# Las piezas de columna y now()
from sqlalchemy import Identity, String, Text, func
# Mapped y mapped_column declaran columnas; relationship, relaciones
from sqlalchemy.orm import Mapped, mapped_column, relationship

# La base declarativa (sin el mixin: esta tabla no tiene updated_at)
from app.models.base import Base

# Solo para el revisor de tipos: evita el import circular
if TYPE_CHECKING:
    from app.models.post import Post


# El modelo de la tabla categories
class Category(Base):
    __tablename__ = "categories"

    # id generado por PostgreSQL; name y slug únicos
    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text)  # opcional: puede ser NULL
    # Sin updated_at: en la Week 7 las categorías solo tienen created_at.
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    # Sin cascade: borrar una categoría NO borra sus posts. PostgreSQL les pone
    # category_id = NULL (ON DELETE SET NULL); passive_deletes=True evita que el ORM
    # cargue los posts solo para hacer lo mismo.
    posts: Mapped[list["Post"]] = relationship(
        back_populates="category", passive_deletes=True, order_by="Post.id"
    )

    # Una representación corta para depurar
    def __repr__(self) -> str:
        return f"Category(id={self.id}, slug={self.slug!r})"
