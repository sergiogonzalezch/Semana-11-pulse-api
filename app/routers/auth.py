# APIRouter, BackgroundTasks, Depends y status de FastAPI; el form de OAuth2
from fastapi import APIRouter, BackgroundTasks, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

# Las dependencias que arman los services y el usuario actual
from app.dependencies import get_auth_service, get_current_user, get_user_service
# Modelo, schemas (RefreshRequest es nuevo) y services
from app.models import User
from app.schemas.auth import RefreshRequest, Token
from app.schemas.user import UserRegister, UserResponse
from app.services.auth_service import AuthService
from app.services.user_service import UserService
# El evento de analytics, que corre después de responder
from app.tasks import log_event

# Todas las rutas de este archivo bajo /auth; el /api/v1 lo pone api_router (app/api.py)
router = APIRouter(prefix="/auth", tags=["auth"])

# El 401 que se documenta en /docs para las rutas con token
UNAUTHORIZED = {401: {"description": "Falta el token, es inválido o venció"}}


# POST /register: 201 con el usuario creado
@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED,
             summary="Registrarse", responses={409: {"description": "username o email repetido"}})
async def register(
    # El body validado con UserRegister y el service de usuarios
    data: UserRegister,
    # Las tareas de este request
    background_tasks: BackgroundTasks,
    users: UserService = Depends(get_user_service),
) -> UserResponse:
    """Crea una cuenta con rol user. Los editores y los admins los nombra un admin."""
    # El service crea al usuario con rol user
    user = await users.register(data)
    # El evento de analytics se escribe después de responder: el registro no lo espera
    background_tasks.add_task(log_event, "user_registered",
                              {"user_id": user.id, "username": user.username})
    return user


# POST /token: el login; ahora devuelve también el refresh token
@router.post("/token", response_model=Token, summary="Login (OAuth2 password flow)",
             responses={401: {"description": "Usuario o contraseña incorrectos"},
                        403: {"description": "La cuenta está desactivada"}})
async def login(
    # Depends() sin argumentos: FastAPI arma el form con username y password
    form: OAuth2PasswordRequestForm = Depends(),
    auth: AuthService = Depends(get_auth_service),
) -> Token:
    """Recibe username y password como form data (no JSON: así lo define OAuth2) y
    devuelve un access token (15 minutos) y un refresh token (7 días). Es la ruta que usa
    el botón Authorize de /docs."""
    # Comprueba la contraseña y emite el par
    return await auth.login(form.username, form.password)


# POST /refresh: cambia un refresh por un par nuevo
@router.post("/refresh", response_model=Token, summary="Renovar los tokens",
             responses={401: {"description": "Refresh token inválido, vencido o ya usado"},
                        403: {"description": "La cuenta está desactivada"}})
async def refresh(
    # El body: el refresh token, en JSON
    data: RefreshRequest,
    auth: AuthService = Depends(get_auth_service),
) -> Token:
    """Cambia un refresh token vigente por un par nuevo. El que mandas queda revocado:
    cada refresh token sirve una sola vez."""
    # El service rota el token
    return await auth.refresh(data.refresh_token)


# POST /logout: 204 sin body
@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Cerrar sesión",
             responses={401: {"description": "Refresh token inválido"}})
async def logout(
    # El body: el refresh token que se revoca
    data: RefreshRequest,
    auth: AuthService = Depends(get_auth_service),
) -> None:
    """Revoca el refresh token. El access token que tengas sigue valiendo hasta que venza."""
    # El service lo revoca
    await auth.logout(data.refresh_token)


# GET /me: necesita un access token
@router.get("/me", response_model=UserResponse, summary="Quién soy", responses=UNAUTHORIZED)
async def me(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Devuelve el usuario del token."""
    # get_current_user ya validó el token y leyó al usuario
    return current_user
