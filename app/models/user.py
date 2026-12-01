# Para importar Comment y Post solo al revisar tipos (evita importaciones circulares)
from typing import TYPE_CHECKING

# Las piezas de columna: constraint, identidad, tipo y texto SQL
from sqlalchemy import CheckConstraint, Identity, String, text
# Mapped y mapped_column declaran columnas; relationship, relaciones
from sqlalchemy.orm import Mapped, mapped_column, relationship

# La base declarativa y las columnas created_at/updated_at
from app.models.base import Base, TimestampMixin

# Estos imports no corren en ejecución: solo los ve el revisor de tipos
if TYPE_CHECKING:
    from app.models.comment import Comment
    from app.models.post import Post
    from app.models.refresh_token import RefreshToken


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        # Se llama users_role_check, como la que PostgreSQL creó en la Week 7.
        CheckConstraint("role IN ('admin', 'editor', 'user')", name="role"),
    )

    # id generado por PostgreSQL (GENERATED ALWAYS AS IDENTITY)
    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    # email y username únicos, como en el schema de la Week 7
    email: Mapped[str] = mapped_column(String(255), unique=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    # El hash, nunca la contraseña. bcrypt ocupa 60 caracteres; 255 deja lugar para otro
    # algoritmo (un hash de argon2 ocupa unos 100). Llegó con una migración (Week 9).
    hashed_password: Mapped[str] = mapped_column(String(255))
    # El rol y si la cuenta está activa; los defaults los pone la base
    role: Mapped[str] = mapped_column(String(20), server_default="user")
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))

    # Borrar un usuario borra sus posts y sus comentarios. Lo hace PostgreSQL
    # (ON DELETE CASCADE); passive_deletes=True le dice al ORM que no lo haga él.
    posts: Mapped[list["Post"]] = relationship(
        back_populates="author", cascade="all, delete-orphan", passive_deletes=True,
        order_by="Post.id",
    )
    comments: Mapped[list["Comment"]] = relationship(
        back_populates="author", cascade="all, delete-orphan", passive_deletes=True,
        order_by="Comment.id",
    )
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
        order_by="RefreshToken.id",
    )

    # Una representación corta para depurar, sin el hash
    def __repr__(self) -> str:
        return f"User(id={self.id}, username={self.username!r}, role={self.role!r})"
