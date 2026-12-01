# jwt para sus excepciones; AsyncSession para tipar la sesión
import jwt
from sqlalchemy.ext.asyncio import AsyncSession

# Los errores, el modelo y los dos repositories
from app.exceptions import ForbiddenError, UnauthorizedError
from app.models import User
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.user_repository import UserRepository
# La respuesta y las funciones de app/security.py
from app.schemas.auth import Token
from app.security import (
    REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    password_hash,
    verify_password,
)

# Un hash de bcrypt de una contraseña que no importa, con el mismo costo que los reales.
# Se calcula una vez, al importar. Sirve para que "ese usuario no existe" tarde lo mismo
# que "contraseña incorrecta": si no, el tiempo de respuesta delata qué usernames existen.
DUMMY_HASH = password_hash.hash("dummy-password-for-timing")

# El mismo mensaje en los dos casos: el cliente no debe saber cuál de los dos falló.
BAD_CREDENTIALS = "Usuario o contraseña incorrectos"


class AuthService:
    """El login, la rotación de refresh tokens y el logout."""

    # La sesión (para el commit) y los repositories de usuarios y tokens
    def __init__(
        self,
        db: AsyncSession,
        users: UserRepository,
        tokens: RefreshTokenRepository,
    ) -> None:
        # Se guardan para los métodos de abajo
        self.db = db
        self.users = users
        self.tokens = tokens

    async def authenticate(self, username: str, password: str) -> User:
        # bcrypt no acepta más de 72 bytes: verify lanzaría ValueError (un 500). Ninguna
        # contraseña guardada es tan larga, así que es incorrecta: el mismo 401, el mismo tiempo.
        if len(password.encode()) > 72:
            await verify_password("x", DUMMY_HASH)
            raise UnauthorizedError(BAD_CREDENTIALS)
        # Busca al usuario por su username
        user = await self.users.get_by_username(username)
        if user is None:
            await verify_password(password, DUMMY_HASH)  # tarda lo mismo, y se descarta
            raise UnauthorizedError(BAD_CREDENTIALS)
        # Contraseña incorrecta: el mismo 401 y el mismo mensaje
        if not await verify_password(password, user.hashed_password):
            raise UnauthorizedError(BAD_CREDENTIALS)
        # Después de la contraseña: solo quien la sabe se entera de que la cuenta está inactiva.
        if not user.is_active:
            raise ForbiddenError("La cuenta está desactivada")
        # Todo bien: el usuario autenticado
        return user

    async def login(self, username: str, password: str) -> Token:
        # Comprueba la contraseña y emite el par
        user = await self.authenticate(username, password)
        token = await self._issue_tokens(user)
        # Confirma el INSERT del refresh token
        await self.db.commit()
        return token

    async def refresh(self, refresh_token: str) -> Token:
        """Rotación: el refresh token que llega se revoca y se emite un par nuevo.

        Si llega uno que YA estaba revocado, alguien lo guardó y lo está reusando (o el
        cliente legítimo, con uno viejo): no hay forma de saber quién es quién, así que se
        revocan todos los del usuario y los dos tienen que volver a hacer login.
        """
        # Verifica el token: firma, exp, tipo y jti
        payload = self._decode_refresh(refresh_token)
        user_id = int(payload["sub"])
        # Intenta revocarlo; si no pudo, ya estaba revocado o no existe
        if not await self.tokens.revoke(payload["jti"]):
            # Un jti que nunca se emitió
            if await self.tokens.get(payload["jti"]) is None:
                raise UnauthorizedError("Refresh token inválido")
            # Ya estaba revocado: es un reuso, se cierran todas las sesiones
            await self.tokens.revoke_all_for_user(user_id)
            # Commit ANTES de lanzar el error: al salir con una excepción, la sesión se
            # cierra con rollback y la revocación se perdería.
            await self.db.commit()
            raise UnauthorizedError(
                "Refresh token ya usado: por seguridad se cerraron todas tus sesiones"
            )
        # El usuario puede haber sido borrado o desactivado
        user = await self.users.get(user_id)
        if user is None:
            raise UnauthorizedError("Refresh token inválido: el usuario ya no existe")
        if not user.is_active:
            await self.db.commit()  # el token usado queda revocado igual
            raise ForbiddenError("La cuenta está desactivada")
        # El par nuevo; el commit confirma la revocación y el INSERT
        token = await self._issue_tokens(user)
        await self.db.commit()
        return token

    async def logout(self, refresh_token: str) -> None:
        """Revoca el refresh token. El access token sigue sirviendo hasta que venza:
        un JWT no se puede "apagar" sin consultar una lista en cada request."""
        # Verifica el token; uno vencido no hace falta revocarlo
        try:
            payload = decode_token(refresh_token, REFRESH)
        except jwt.ExpiredSignatureError:
            return  # ya no sirve para nada: no hay nada que revocar
        except jwt.InvalidTokenError:
            raise UnauthorizedError("Refresh token inválido") from None
        await self.tokens.revoke(payload["jti"])  # si ya estaba revocado, no pasa nada
        # Confirma la revocación
        await self.db.commit()

    async def _issue_tokens(self, user: User) -> Token:
        # Un refresh token nuevo y su jti, que se guarda en la base
        refresh_token, jti, expires_at = create_refresh_token(user.id)
        await self.tokens.add(user.id, jti, expires_at)
        # El par: un access nuevo y el refresh nuevo
        return Token(
            access_token=create_access_token(user.id, user.role),
            refresh_token=refresh_token,
        )

    # No usa self: es una función auxiliar
    @staticmethod
    def _decode_refresh(refresh_token: str) -> dict:
        # Cada falla del token es un 401 con su mensaje
        try:
            return decode_token(refresh_token, REFRESH)
        except jwt.ExpiredSignatureError:
            raise UnauthorizedError("El refresh token venció: inicia sesión otra vez") from None
        except jwt.InvalidTokenError:
            raise UnauthorizedError("Refresh token inválido") from None
