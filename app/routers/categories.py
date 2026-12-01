# APIRouter, Depends y status de FastAPI
from fastapi import APIRouter, Depends, status

# El service, la fábrica de roles y los schemas de categorías
from app.dependencies import get_category_service, require_role
from app.schemas.category import CategoryCreate, CategoryResponse
from app.schemas.user import UserRole
from app.services.category_service import CategoryService

# Todas las rutas bajo /categories; el /api/v1 lo pone api_router
router = APIRouter(prefix="/categories", tags=["categories"])

# Los errores que se documentan en /docs
NOT_FOUND = {404: {"description": "La categoría no existe"}}
CONFLICT = {409: {"description": "name o slug repetido"}}
# El 401 y el 403 de las rutas solo para admin
ADMIN_ONLY = {401: {"description": "Falta el token, es inválido o venció"},
              403: {"description": "Solo un admin"}}


# GET /categories: pública, sin token
@router.get("", response_model=list[CategoryResponse], summary="Listar categorías")
async def list_categories(
    categories: CategoryService = Depends(get_category_service),
) -> list[CategoryResponse]:
    """Devuelve todas las categorías, con cuántos posts tiene cada una."""
    # Todas, con su conteo de posts
    return await categories.list_all()


# GET /categories/{id}: pública
@router.get("/{category_id}", response_model=CategoryResponse, summary="Obtener una categoría",
            responses=NOT_FOUND)
async def get_category(
    category_id: int,
    categories: CategoryService = Depends(get_category_service),
) -> CategoryResponse:
    """Busca una categoría por su id."""
    # 404 si no existe
    return await categories.get_response(category_id)


# POST /categories: la dependencia del rol va en el decorador
@router.post("", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED,
             summary="Crear una categoría", responses={**CONFLICT, **ADMIN_ONLY},
             dependencies=[Depends(require_role(UserRole.ADMIN))])
async def create_category(
    # El body: name y slug
    data: CategoryCreate,
    categories: CategoryService = Depends(get_category_service),
) -> CategoryResponse:
    """Crea una categoría. El nombre y el slug no se pueden repetir."""
    # El rol ya se revisó antes de leer el body
    return await categories.create(data)


# DELETE /categories/{id}: también solo admin
@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Borrar una categoría", responses={**NOT_FOUND, **ADMIN_ONLY},
               dependencies=[Depends(require_role(UserRole.ADMIN))])
async def delete_category(
    category_id: int,
    categories: CategoryService = Depends(get_category_service),
) -> None:
    """Borra una categoría. Sus posts quedan sin categoría (ON DELETE SET NULL)."""
    # Borra; los posts quedan sin categoría
    await categories.delete(category_id)
