# APIRouter, Depends, Response y status de FastAPI
from fastapi import APIRouter, Depends, Response, status

# El JSON del caché, tal cual, con su header X-Cache
from app.cache import json_response
# La paginación, el service y la fábrica de roles
from app.dependencies import PaginationParams, get_user_service, require_role
# Los schemas y el service de usuarios
from app.schemas.user import UserCreate, UserResponse, UserRole, UserUpdate
from app.services.user_service import UserService

# Todas las rutas de /users son de admin: la dependencia va una vez, en el router.
# Cada usuario ve sus propios datos en /api/v1/auth/me.
router = APIRouter(
    # El /api/v1 lo pone api_router
    prefix="/users",
    tags=["users"],
    # Todas sus rutas: solo admin
    dependencies=[Depends(require_role(UserRole.ADMIN))],
    # Los errores que agrega a todas sus rutas en /docs
    responses={401: {"description": "Falta el token, es inválido o venció"},
               403: {"description": "Solo un admin"}},
)

# Los demás errores que se documentan, por ruta
NOT_FOUND = {404: {"description": "El usuario no existe"}}
CONFLICT = {409: {"description": "username o email repetido, o el usuario tiene posts"}}


# GET /users: la lista, paginada
@router.get("", response_model=list[UserResponse], summary="Listar usuarios")
async def list_users(
    # skip y limit de la query, y el service
    page: PaginationParams = Depends(),
    users: UserService = Depends(get_user_service),
) -> list[UserResponse]:
    """Devuelve una página de usuarios, ordenados por id."""
    # Pide la página al service
    return await users.list_all(page.skip, page.limit)


# GET /users/{id}: 404 si no existe
@router.get("/{user_id}", response_model=UserResponse, summary="Obtener un usuario",
            responses=NOT_FOUND)
async def get_user(user_id: int, users: UserService = Depends(get_user_service)) -> Response:
    """Busca un usuario por su id. Sale de Redis mientras esté en el caché (X-Cache)."""
    # El service lanza NotFoundError si no está
    body, source = await users.get_json(user_id)
    return json_response(body, source)


# POST /users: 201 con el usuario creado
@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED,
             summary="Crear un usuario", responses=CONFLICT)
async def create_user(
    # El body validado con UserCreate (con role)
    data: UserCreate,
    users: UserService = Depends(get_user_service),
) -> UserResponse:
    """Crea un usuario con cualquier rol. El username y el email no se pueden repetir."""
    # El service hashea la contraseña y guarda
    return await users.create(data)


# PUT /users/{id}: 404 o 409 si choca
@router.put("/{user_id}", response_model=UserResponse, summary="Actualizar un usuario",
            responses={**NOT_FOUND, **CONFLICT})
async def update_user(
    user_id: int,
    # Solo los campos que lleguen en el body
    data: UserUpdate,
    users: UserService = Depends(get_user_service),
) -> UserResponse:
    """Actualización parcial: email, role o is_active."""
    # El service aplica los cambios
    return await users.update(user_id, data)


# DELETE /users/{id}: 204 sin body
@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Borrar un usuario", responses={**NOT_FOUND, **CONFLICT})
async def delete_user(user_id: int, users: UserService = Depends(get_user_service)) -> None:
    """Borra un usuario sin posts (sus comentarios se borran con él). Con posts, responde 409."""
    # El service borra o lanza 404/409
    await users.delete(user_id)
