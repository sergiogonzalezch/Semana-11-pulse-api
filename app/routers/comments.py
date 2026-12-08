# APIRouter, BackgroundTasks, Depends y status de FastAPI
from fastapi import APIRouter, BackgroundTasks, Depends, status
# El cliente de Redis: el aviso se publica ahí (Semana 11)
from redis.asyncio import Redis

# El service, el usuario (obligatorio u opcional) y los schemas
from app.dependencies import get_comment_service, get_current_user, get_optional_user
from app.models import User
# Los schemas de comentarios y las dos tareas que corren después de responder
from app.schemas.comment import CommentCreate, CommentResponse, CommentUpdate
from app.tasks import push_notification, send_comment_email
from app.services.comment_service import CommentService
# La dependencia que entrega el cliente de Redis de la app
from app.redis_client import get_redis

# Sin prefix propio: sus rutas empiezan con /posts/... y con /comments/...
# El /api/v1 lo pone api_router
router = APIRouter(tags=["comments"])

# Los errores que se documentan en /docs
NOT_FOUND = {404: {"description": "El post o el comentario no existe"}}
AUTH = {401: {"description": "Falta el token, es inválido o venció"},
        403: {"description": "El comentario no es tuyo"}}


# GET: los comentarios de un post que puedes ver
@router.get("/posts/{post_id}/comments", response_model=list[CommentResponse],
            summary="Listar los comentarios de un post", responses=NOT_FOUND)
async def list_comments(
    post_id: int,
    # Quién mira (o None) y el service
    viewer: User | None = Depends(get_optional_user),
    comments: CommentService = Depends(get_comment_service),
) -> list[CommentResponse]:
    """Devuelve los comentarios de un post que puedes ver, del más viejo al más nuevo."""
    # 404 si el post no existe o es un borrador ajeno
    return await comments.list_for_post(post_id, viewer)


# POST: comentar, con sesión
@router.post("/posts/{post_id}/comments", response_model=CommentResponse,
             status_code=status.HTTP_201_CREATED, summary="Comentar un post",
             responses={**NOT_FOUND, **AUTH})
async def create_comment(
    # El post de la ruta y el body validado
    post_id: int,
    data: CommentCreate,
    # FastAPI la crea por request; lo que se agrega corre después de responder
    background_tasks: BackgroundTasks,
    # Quien manda el token es el autor del comentario
    author: User = Depends(get_current_user),
    comments: CommentService = Depends(get_comment_service),
    # El cliente de Redis, para publicar el aviso
    redis: Redis = Depends(get_redis),
) -> CommentResponse:
    """Agrega un comentario a tu nombre. Cualquier usuario con sesión puede comentar.
    Si el post es de otro, su autor recibe una notificación al instante."""
    # El autor viaja como argumento, no en el body
    comment, notification = await comments.create(post_id, data, author)
    # El aviso y el email, DESPUÉS de responder: el que comenta no los espera.
    # Se pasa el id, no el objeto: cada tarea abre su propia sesión y lo vuelve a leer.
    if notification is not None:
        # Primero el WebSocket (rápido), después el email (lento): corren en ese orden
        background_tasks.add_task(push_notification, redis, notification.id)
        background_tasks.add_task(send_comment_email, notification.id)
    # La respuesta sale ya, con el comentario
    return comment


# PUT: editar, con sesión; la propiedad la revisa el service
@router.put("/comments/{comment_id}", response_model=CommentResponse,
            summary="Editar un comentario", responses={**NOT_FOUND, **AUTH})
async def update_comment(
    comment_id: int,
    data: CommentUpdate,
    # Quién hace el request
    current_user: User = Depends(get_current_user),
    comments: CommentService = Depends(get_comment_service),
) -> CommentResponse:
    """Cambia el texto del comentario, solo su autor o un admin. updated_at se actualiza solo."""
    # El service revisa la propiedad y cambia el texto
    return await comments.update(comment_id, data, current_user)


# DELETE: borrar, con sesión; solo el autor o un admin
@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Borrar un comentario", responses={**NOT_FOUND, **AUTH})
async def delete_comment(
    comment_id: int,
    # Quién hace el request
    current_user: User = Depends(get_current_user),
    comments: CommentService = Depends(get_comment_service),
) -> None:
    """Borra un comentario, solo su autor o un admin."""
    # El service revisa la propiedad y borra
    await comments.delete(comment_id, current_user)
