# La sesión, para el commit
from sqlalchemy.ext.asyncio import AsyncSession

# El caché, la key de un usuario y su TTL (Week 11)
from app.cache import Cache, user_key
from app.config import settings
# Los errores de negocio, el modelo, el repository y los schemas
from app.exceptions import InUseError, NotFoundError
from app.models import User
from app.repositories.user_repository import UserRepository
from app.schemas.user import UserCreate, UserRegister, UserResponse, UserRole, UserUpdate
# El hash de la contraseña, en un thread
from app.security import hash_password


class UserService:
    """Las reglas de los usuarios. El repository trae los datos; el service hace el commit."""

    # La sesión del request, el repository que la usa y el caché
    def __init__(self, db: AsyncSession, users: UserRepository, cache: Cache) -> None:
        self.db = db
        self.users = users
        # El caché: lo usan get_json, update y delete
        self.cache = cache

    # Una página de usuarios
    async def list_all(self, skip: int, limit: int) -> list[User]:
        return await self.users.list(skip, limit)

    # Busca el usuario: 404 si no existe
    async def get_by_id(self, user_id: int) -> User:
        user = await self.users.get(user_id)
        if user is None:
            raise NotFoundError("El usuario", user_id)
        # Existe: se devuelve
        return user

    async def get_json(self, user_id: int) -> tuple[str, str]:
        """El usuario como JSON, y de dónde salió: cache-aside con el TTL de un usuario."""

        # Si no está en Redis: la base (404 si no existe), serializado con UserResponse
        async def fetch() -> tuple[str, bool]:
            user = await self.get_by_id(user_id)
            return UserResponse.model_validate(user).model_dump_json(), True

        # Redis primero; si no está, fetch, y se guarda
        return await self.cache.get_or_set(user_key(user_id), settings.cache_ttl_user, fetch)

    async def create(self, data: UserCreate) -> User:
        # La contraseña se convierte en hash aquí y no se guarda en ningún otro lado.
        user = User(
            **data.model_dump(mode="json", exclude={"password"}),
            hashed_password=await hash_password(data.password),
        )
        # El INSERT (un repetido sale como 409) y el commit
        await self.users.add(user)
        await self.db.commit()
        return user

    async def register(self, data: UserRegister) -> User:
        """El registro público: lo mismo que create, con el rol fijo en user."""
        # Un UserCreate con role=user: el body no puede elegir el rol
        return await self.create(UserCreate(**data.model_dump(), role=UserRole.USER))

    async def update(self, user_id: int, data: UserUpdate) -> User:
        # Busca el usuario (404 si no existe) y aplica solo lo que llegó
        user = await self.get_by_id(user_id)
        for field, value in data.model_dump(mode="json", exclude_unset=True).items():
            setattr(user, field, value)
        # Manda el UPDATE y confirma
        await self.users.save(user)
        await self.db.commit()
        # updated_at lo calculó PostgreSQL (onupdate=now()): hay que pedírselo.
        await self.users.refresh(user)
        # Write-through: la versión nueva se escribe en el caché en el mismo request. El
        # siguiente GET es un hit, y ya con los datos nuevos.
        body = UserResponse.model_validate(user).model_dump_json()
        await self.cache.set(user_key(user.id), body, settings.cache_ttl_user)
        return user

    async def delete(self, user_id: int) -> None:
        # Busca el usuario: 404 si no existe
        user = await self.get_by_id(user_id)
        # La base borraría sus posts en cascada. El negocio prefiere no hacerlo por accidente.
        post_count = await self.users.count_posts(user_id)
        # Con posts: 409 IN_USE
        if post_count:
            raise InUseError("El usuario", user_id, post_count)
        await self.users.delete(user)  # sus comentarios se van por ON DELETE CASCADE
        await self.db.commit()
        # Invalidación: sin esta línea, GET /users/{id} seguiría sirviendo al usuario borrado
        await self.cache.delete(user_key(user_id))
