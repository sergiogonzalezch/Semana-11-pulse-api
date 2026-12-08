# Los tipos de lo que devuelve la fábrica: una función async
from collections.abc import Awaitable, Callable

# jwt para sus excepciones; Depends y Query de FastAPI; el esquema OAuth2
import jwt
from fastapi import Depends, Query
from fastapi.security import OAuth2PasswordBearer
# El cliente de Redis, para tipar get_cache
from redis.asyncio import Redis
# El tipo de la sesión que entrega get_db
from sqlalchemy.ext.asyncio import AsyncSession

# El caché (Week 11) y el cliente de Redis que creó el lifespan
from app.cache import Cache
from app.redis_client import get_redis
# La sesión por request, los errores 401/403 y el modelo User
from app.database import get_db
from app.exceptions import ForbiddenError, UnauthorizedError
from app.models import User
# Los repositories: uno por tabla
from app.repositories.category_repository import CategoryRepository
from app.repositories.comment_repository import CommentRepository
# El repository de las notificaciones (Week 10)
from app.repositories.notification_repository import NotificationRepository
from app.repositories.post_repository import PostRepository
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.tag_repository import TagRepository
from app.repositories.user_repository import UserRepository
# El enum del filtro de estado y la verificación del token
from app.schemas.post import PostStatus
# El Enum de roles, para la firma de require_role
from app.schemas.user import UserRole
from app.security import ACCESS, decode_token
# Los services que arma cada dependencia (el del autoguardado es de la Semana 11)
from app.services.auth_service import AuthService
from app.services.autosave_service import AutosaveService
from app.services.category_service import CategoryService
from app.services.comment_service import CommentService
# Y su service
from app.services.notification_service import NotificationService
from app.services.post_service import PostService
from app.services.user_service import UserService

# Cada request arma sus services con repositories que comparten UNA sesión:
# todo lo que hace un request es una sola transacción.


# El caché: el cliente de Redis (uno para toda la app) envuelto en lecturas seguras
def get_cache(redis: Redis = Depends(get_redis)) -> Cache:
    return Cache(redis)


# Un UserService con su repository y el caché, sobre la sesión del request
def get_user_service(
    db: AsyncSession = Depends(get_db), cache: Cache = Depends(get_cache)
) -> UserService:
    return UserService(db, UserRepository(db), cache)


# Lo mismo para categorías: borrar una cambia los posts que están en el caché
def get_category_service(
    db: AsyncSession = Depends(get_db), cache: Cache = Depends(get_cache)
) -> CategoryService:
    # Con el caché: al borrar una categoría, CategoryService invalida los posts
    return CategoryService(db, CategoryRepository(db), cache)


# Los posts necesitan categorías y tags para validar, y el caché
def get_post_service(
    db: AsyncSession = Depends(get_db), cache: Cache = Depends(get_cache)
) -> PostService:
    # Los tres repositories sobre la misma sesión, y el caché
    return PostService(
        db, PostRepository(db), CategoryRepository(db), TagRepository(db), cache
    )


# Los comentarios guardan también la notificación para el autor del post
def get_comment_service(db: AsyncSession = Depends(get_db)) -> CommentService:
    return CommentService(
        db, CommentRepository(db), PostRepository(db), NotificationRepository(db)
    )


# Las notificaciones de quien hace el request
def get_notification_service(db: AsyncSession = Depends(get_db)) -> NotificationService:
    return NotificationService(db, NotificationRepository(db))


def get_auth_service(db: AsyncSession = Depends(get_db)) -> AuthService:
    return AuthService(db, UserRepository(db), RefreshTokenRepository(db))


# El autoguardado vive solo en Redis: su service no recibe la sesión de la base
def get_autosave_service(redis: Redis = Depends(get_redis)) -> AutosaveService:
    return AutosaveService(redis)


# --- Autenticación -----------------------------------------------------------------------

# Lee el header "Authorization: Bearer <token>" y le dice a Swagger dónde está el login
# (el botón Authorize). auto_error=False: si falta el token devuelve None y el 401 lo
# lanzamos nosotros, con el mismo formato que el resto de los errores de la API.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)


# El token llega del header (o None); la sesión, de get_db
async def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Quién hace el request: el usuario del token, leído de la base en cada request.

    Se lee de la base (y no solo del token) para que una cuenta desactivada o un rol que
    cambió cuenten desde el siguiente request, no cuando venza el token.
    """
    # Sin header Authorization: 401
    if token is None:
        raise UnauthorizedError("Falta el token: inicia sesión en /api/v1/auth/token")
    # Verifica firma, exp y tipo; cada falla es un 401 con su mensaje
    try:
        payload = decode_token(token, ACCESS)
    except jwt.ExpiredSignatureError:
        raise UnauthorizedError("El token venció: pide uno nuevo") from None
    except jwt.InvalidTokenError:
        raise UnauthorizedError("Token inválido") from None
    # sub es el id del usuario, como string: se lee de la base
    user = await UserRepository(db).get(int(payload["sub"]))
    # Un token de un usuario que ya fue borrado
    if user is None:
        raise UnauthorizedError("Token inválido: el usuario ya no existe")
    # Cuenta desactivada después de emitir el token: 403
    if not user.is_active:
        raise ForbiddenError("La cuenta está desactivada")
    # El usuario de este request, para la ruta que lo pida
    return user


async def get_optional_user(
    token: str | None = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """Para las rutas públicas que muestran más si sabemos quién eres (los borradores).

    Sin token: None (anónimo). Con un token que no sirve: 401, igual que en una ruta
    protegida. Mejor avisar que tratar a alguien como anónimo porque su token venció.
    """
    # Sin header Authorization: 401
    if token is None:
        return None
    return await get_current_user(token, db)


# --- Autorización ------------------------------------------------------------------------


def require_role(*roles: UserRole) -> Callable[..., Awaitable[User]]:
    """Una fábrica de dependencias: require_role(UserRole.ADMIN) devuelve una dependencia
    que primero autentica (get_current_user: 401) y después revisa el rol (403)."""
    # Los valores de texto de los roles que pasan
    allowed = [role.value for role in roles]

    # La dependencia real: primero get_current_user (401), después el rol
    async def check_role(user: User = Depends(get_current_user)) -> User:
        # El rol leído de la base no está en la lista: 403
        if user.role not in allowed:
            raise ForbiddenError(
                f"Tu rol ({user.role}) no puede hacer esto. Se requiere: {', '.join(allowed)}"
            )
        # Pasa: la ruta recibe al usuario
        return user

    # La fábrica devuelve la dependencia, sin llamarla
    return check_role


# skip y limit como query params, validados por FastAPI
class PaginationParams:
    def __init__(
        self,
        skip: int = Query(default=0, ge=0, description="Cuántos resultados saltar"),
        limit: int = Query(default=20, ge=1, le=100, description="Máximo de resultados (1-100)"),
    ) -> None:
        # Se guardan para que el router los pase al service
        self.skip = skip
        self.limit = limit


# Los filtros opcionales de GET /posts
class PostFilterParams:
    def __init__(
        self,
        status: PostStatus | None = Query(default=None, description="Filtra por estado"),
        category_id: int | None = Query(default=None, description="Filtra por categoría"),
        tag: str | None = Query(default=None, min_length=2, description="Filtra por slug de tag"),
        author_id: int | None = Query(default=None, description="Filtra por autor"),
    ) -> None:
        # Se guardan tal cual; None significa sin filtro
        self.status = status
        self.category_id = category_id
        self.tag = tag
        self.author_id = author_id
