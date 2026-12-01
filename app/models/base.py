"""La base de todos los modelos, y el mixin de fechas que comparten users y posts."""

# datetime para la anotación de las fechas
from datetime import datetime

# Los tipos de columna, el metadata y now()
from sqlalchemy import BigInteger, DateTime, MetaData, func
# AsyncAttrs: cargar relaciones con await
from sqlalchemy.ext.asyncio import AsyncAttrs
# La base declarativa y la forma de declarar columnas
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Los mismos nombres que PostgreSQL pone solo a las constraints sin nombre
# (users_pkey, users_email_key, posts_author_id_fkey, posts_status_check...).
# Así, lo que SQLAlchemy cree o borre en una migración se llama igual que en la Week 7.
NAMING_CONVENTION = {
    "pk": "%(table_name)s_pkey",
    "uq": "%(table_name)s_%(column_0_name)s_key",
    "ck": "%(table_name)s_%(constraint_name)s_check",
    "fk": "%(table_name)s_%(column_0_name)s_fkey",
}


# La clase de la que heredan todos los modelos
class Base(AsyncAttrs, DeclarativeBase):
    """Todos los modelos heredan de aquí y comparten el mismo metadata.

    AsyncAttrs agrega `await obj.awaitable_attrs.relacion`: cargar una relación con await.
    """

    # Un solo metadata, con los nombres de constraints de PostgreSQL
    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    # Cómo se traduce cada tipo de Python cuando la columna no dice otra cosa.
    # Sin esto, Mapped[int] sería INTEGER y Mapped[datetime] un TIMESTAMP sin zona.
    type_annotation_map = {
        int: BigInteger,
        datetime: DateTime(timezone=True),
    }


# Las dos fechas que comparten users, posts y comments
class TimestampMixin:
    """created_at y updated_at, como en la Week 7: los pone PostgreSQL con now()."""

    # created_at lo pone PostgreSQL al insertar
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # onupdate: SQLAlchemy agrega updated_at = now() a cada UPDATE que genera.
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
