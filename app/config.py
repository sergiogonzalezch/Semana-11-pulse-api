"""La configuración de la app, en un solo lugar. pydantic-settings la lee del entorno y del .env."""

# Path para las rutas de archivos; Literal para los valores posibles de APP_ENV
from pathlib import Path
from typing import Literal

# Field para opciones de un campo; field_validator para revisar un valor
from pydantic import Field, field_validator
# BaseSettings lee el entorno; SettingsConfigDict lo configura
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Cada campo se llena con la variable de entorno del mismo nombre (sin importar mayúsculas).

    Si la variable no existe, con la línea del .env. Si está en los dos lados, gana el entorno.
    """

    # env_file es relativo a la carpeta desde donde corres el comando: siempre desde pulse-api/.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # Nombre y versión que muestra /docs
    app_name: str = "Pulse API"
    version: str = "0.4.0"
    # Sin default: si no está en el entorno ni en el .env, la app no arranca.
    # repr=False: print(settings) no muestra la contraseña.
    database_url: str = Field(repr=False)
    # Los orígenes del navegador que CORS deja pasar
    cors_origins: list[str] = ["http://localhost:5500", "http://127.0.0.1:5500"]

    # El pool de conexiones (Week 8). DB_ECHO=1 en el .env o en el entorno muestra el SQL.
    db_echo: bool = False
    db_pool_size: int = 5  # conexiones que el pool mantiene abiertas
    db_max_overflow: int = 10  # extra en un pico; se cierran al devolverse
    db_pool_timeout: int = 30  # segundos esperando una conexión libre antes de fallar
    db_pool_recycle: int = 1800  # segundos: una conexión más vieja se reemplaza
    db_pool_pre_ping: bool = True  # probar la conexión antes de entregarla

    # Los JWT (Week 9). Quien tiene la clave puede fabricar un token de cualquier usuario:
    # vive solo en el .env. Mínimo 32 caracteres (HS256 firma con una clave de 256 bits).
    jwt_secret_key: str = Field(min_length=32, repr=False)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    # Las background tasks (Week 10). Los archivos van en var/, que git ignora.
    # El "email" es simulado: tarda EMAIL_DELAY_SECONDS y se escribe en outbox.log
    email_delay_seconds: float = 2.0
    outbox_path: Path = Path("var/outbox.log")
    # Los eventos de analytics, una línea JSON por evento
    analytics_path: Path = Path("var/analytics.log")

    # Las imágenes de los posts (Week 10): la carpeta y el tamaño máximo (5 MB)
    upload_dir: Path = Path("var/uploads")
    max_image_bytes: int = 5 * 1024 * 1024

    # El middleware (Week 10). En producción, APP_ENV=production: los 500 no dan detalles
    app_env: Literal["development", "production"] = "development"
    # Requests por minuto por IP: el límite general y el del login
    rate_limit_per_minute: int = 30
    login_rate_limit_per_minute: int = 5

    # Redis (Week 11): la URL incluye el número de base lógica (/0)
    redis_url: str = "redis://localhost:6379/0"
    redis_max_connections: int = 20  # conexiones abiertas a la vez, como el pool de la base
    # Segundos de espera por un comando (y por abrir la conexión) antes de darlo por fallido
    redis_socket_timeout: float = 1.0
    # Cuántos segundos vive cada cosa en el caché: un post cambia poco, la lista más seguido
    cache_ttl_post: int = 300
    cache_ttl_post_list: int = 60
    cache_ttl_user: int = 600
    # El autoguardado del editor vence si nadie lo toca en un día
    autosave_ttl_seconds: int = 86400

    # Revisa la URL apenas se lee, antes de que la app arranque
    @field_validator("database_url")
    @classmethod
    def asyncpg_driver(cls, url: str) -> str:
        # Sin +asyncpg, SQLAlchemy usaría un driver síncrono que no está instalado
        if not url.startswith("postgresql+asyncpg://"):
            scheme = url.split("://")[0]
            # El error dice qué esquema llegó y cuál se espera
            raise ValueError(
                f"empieza con {scheme}://, y tiene que empezar con "
                "postgresql+asyncpg:// (el driver async que usa esta app)"
            )
        # La URL es válida: se guarda tal cual
        return url


# Una sola instancia para toda la app: se lee al importar el módulo
settings = Settings()
