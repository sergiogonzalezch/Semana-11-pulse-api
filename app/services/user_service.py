# La sesión, para el commit
from sqlalchemy.ext.asyncio import AsyncSession

# Los errores de negocio, el modelo, el repository y los schemas
from app.exceptions import InUseError, NotFoundError
from app.models import User
from app.repositories.user_repository import UserRepository
from app.schemas.user import UserCreate, UserRegister, UserRole, UserUpdate
# El hash de la contraseña, en un thread
from app.security import hash_password


class UserService:
    """Las reglas de los usuarios. El repository trae los datos; el service hace el commit."""

    # La sesión del request y el repository que la usa
    def __init__(self, db: AsyncSession, users: UserRepository) -> None:
        self.db = db
        self.users = users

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
