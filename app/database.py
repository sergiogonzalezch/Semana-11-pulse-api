"""La conexión con PostgreSQL: un solo engine y una fábrica de sesiones para toda la app."""

# logging para el SQL de DB_ECHO; AsyncIterator para tipar get_db
import logging
from collections.abc import AsyncIterator

# text para el SELECT del arranque; la excepción base de SQLAlchemy
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
# La sesión async, su fábrica y el engine async
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# La URL y los valores del pool
from app.config import settings

# DB_ECHO=1 muestra el SQL en la terminal de uvicorn. Se hace con el logger y no con
# echo=True: echo agrega su propio handler y, con el logging.basicConfig de main.py,
# cada línea saldría dos veces.
if settings.db_echo:
    logging.getLogger("sqlalchemy.engine").setLevel(logging.INFO)

# El engine guarda el pool de conexiones. Se crea UNA vez, al importar este módulo,
# y lo comparten todos los requests. Nunca un engine por request (cápsula 07).
engine = create_async_engine(
    # La URL, y el pool con los valores de Settings
    settings.database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout,
    pool_recycle=settings.db_pool_recycle,
    pool_pre_ping=settings.db_pool_pre_ping,
)

# Cada `async with async_session_factory() as session:` abre una sesión nueva.
# expire_on_commit=False: los objetos siguen legibles después del commit (cápsula 03).
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def check_database() -> str:
    """Pide la versión a PostgreSQL. La usa el arranque: si la base no contesta, la app no
    arranca, con un error que dice qué pasó (fail fast)."""
    try:
        # Una conexión del pool, la consulta más barata que dice algo útil, y se devuelve
        async with engine.connect() as connection:
            version = (await connection.execute(text("SELECT version()"))).scalar_one()
    # Sin servidor, puerto equivocado, contraseña mala: OSError o un error de SQLAlchemy
    except (OSError, SQLAlchemyError) as exc:
        # Solo host, puerto y base: la URL completa lleva la contraseña
        where = settings.database_url.rsplit("@", 1)[-1]
        raise RuntimeError(f"No hay conexión con PostgreSQL en {where}: {exc}") from exc
    # "PostgreSQL 17.9 (Homebrew) on aarch64-apple-darwin..." -> hasta antes de " on "
    return version.split(" on ")[0]


async def get_db() -> AsyncIterator[AsyncSession]:
    """Una sesión por request. Al terminar el request se cierra y devuelve su conexión al pool.

    Aquí NO se hace commit: lo hace cada service cuando termina su trabajo. El código que
    va después del yield corre cuando la respuesta ya salió, y un commit que falla ahí
    llegaría tarde: el cliente ya recibió un 201 por algo que no se guardó.
    """
    # La sesión se abre aquí y se cierra al salir del with
    async with async_session_factory() as session:
        yield session  # el router y el service la usan durante el request
