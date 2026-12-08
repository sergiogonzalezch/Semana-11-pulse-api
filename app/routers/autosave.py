# APIRouter, Depends y status de FastAPI
from fastapi import APIRouter, Depends, status

# El usuario del token y el service
from app.dependencies import get_autosave_service, get_current_user
from app.models import User
# Los schemas y el service del autoguardado
from app.schemas.autosave import AutosaveResponse, AutosaveUpdate
from app.services.autosave_service import AutosaveService

# Todo /autosave es del usuario del token: cada uno ve y cambia solo el suyo.
# El /api/v1 lo pone api_router
router = APIRouter(
    prefix="/autosave",
    tags=["autosave"],
    # Los errores comunes a sus rutas, en /docs
    responses={401: {"description": "Falta el token, es inválido o venció"},
               503: {"description": "Redis no está disponible"}},
)


# GET /autosave: lo que tenías guardado
@router.get("", response_model=AutosaveResponse, summary="Tu autoguardado",
            responses={404: {"description": "No hay nada guardado (o ya venció)"}})
async def get_autosave(
    # Quién pregunta y el service
    current_user: User = Depends(get_current_user),
    autosave: AutosaveService = Depends(get_autosave_service),
) -> AutosaveResponse:
    """El borrador que el editor guardó mientras escribía, si todavía no venció."""
    # 404 si no hay nada; 503 si Redis no contesta
    return await autosave.get(current_user.id)


# PUT /autosave: guardar lo que se lleva escrito
@router.put("", response_model=AutosaveResponse, summary="Guardar el autoguardado")
async def save_autosave(
    # Los campos que cambian, quién guarda y el service
    data: AutosaveUpdate,
    current_user: User = Depends(get_current_user),
    autosave: AutosaveService = Depends(get_autosave_service),
) -> AutosaveResponse:
    """Guarda los campos que mandas (los demás quedan como estaban) y renueva el vencimiento."""
    # Devuelve el autoguardado completo, con su expires_in
    return await autosave.save(current_user.id, data)


# DELETE /autosave: descartar
@router.delete("", status_code=status.HTTP_204_NO_CONTENT, summary="Descartar el autoguardado")
async def discard_autosave(
    # Quién descarta y el service
    current_user: User = Depends(get_current_user),
    autosave: AutosaveService = Depends(get_autosave_service),
) -> None:
    """Borra el autoguardado. Si no había nada, también responde 204."""
    # DEL de una key que no existe no es un error
    await autosave.discard(current_user.id)
