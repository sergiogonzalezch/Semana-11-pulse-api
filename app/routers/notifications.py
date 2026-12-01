# APIRouter, Depends y Query de FastAPI
from fastapi import APIRouter, Depends, Query

# La paginación, el usuario del token y el service
from app.dependencies import PaginationParams, get_current_user, get_notification_service
from app.models import User
# Los schemas de la respuesta y el service
from app.schemas.notification import NotificationPage, NotificationResponse
from app.services.notification_service import NotificationService

# Todo /notifications exige sesión: la dependencia va UNA vez, en el router (cápsula 02).
# Corre antes de cada ruta, aunque la ruta no la pida.
router = APIRouter(
    prefix="/notifications",
    tags=["notifications"],
    dependencies=[Depends(get_current_user)],
    # El 401 se documenta en todas sus rutas de /docs
    responses={401: {"description": "Falta el token, es inválido o venció"}},
)


# GET /notifications: las tuyas, de la más nueva a la más vieja
@router.get("", response_model=NotificationPage, summary="Listar mis notificaciones")
async def list_notifications(
    # Solo las no leídas, si lo pides
    unread_only: bool = Query(default=False, description="Solo las que no has leído"),
    # skip y limit, quién eres y el service
    page: PaginationParams = Depends(),
    # El router ya corrió get_current_user: aquí se pide para usar su valor.
    # FastAPI no lo ejecuta dos veces: lo guarda en caché durante el request.
    current_user: User = Depends(get_current_user),
    notifications: NotificationService = Depends(get_notification_service),
) -> NotificationPage:
    """Devuelve una página de tus notificaciones, el total y cuántas tienes sin leer."""
    # El service filtra por tu id: nunca ves las de otro
    items, total, unread = await notifications.list_for(
        current_user, unread_only, page.skip, page.limit
    )
    # La página con su metadata
    return NotificationPage(
        items=items, total=total, unread=unread, skip=page.skip, limit=page.limit
    )


# PUT /notifications/{id}/read: marcarla como leída
@router.put("/{notification_id}/read", response_model=NotificationResponse,
            summary="Marcar una notificación como leída",
            responses={404: {"description": "No existe, o no es tuya"}})
async def mark_notification_read(
    notification_id: int,
    # Quién eres y el service
    current_user: User = Depends(get_current_user),
    notifications: NotificationService = Depends(get_notification_service),
) -> NotificationResponse:
    """Le pone fecha a read_at. Marcarla dos veces no cambia la fecha."""
    # 404 si no existe o es de otro usuario
    return await notifications.mark_read(notification_id, current_user)
