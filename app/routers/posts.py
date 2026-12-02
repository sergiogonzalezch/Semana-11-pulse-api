# APIRouter, Depends, File, UploadFile, Response y status de FastAPI
from fastapi import APIRouter, Depends, File, Response, UploadFile, status
# FileResponse sirve un archivo del disco; StreamingResponse, un generator
from fastapi.responses import FileResponse, StreamingResponse

# El JSON del caché, tal cual, con su header X-Cache
from app.cache import json_response

# Paginación, filtros, el usuario (obligatorio u opcional), el service y la fábrica de roles
from app.dependencies import (
    PaginationParams,
    PostFilterParams,
    get_current_user,
    get_optional_user,
    get_post_service,
    require_role,
)
# El modelo User, para tipar quién hace el request
from app.models import User
# Los schemas de posts, el Enum de roles y el service
from app.schemas.post import PostCreate, PostPage, PostResponse, PostUpdate
from app.schemas.user import UserRole
from app.services.post_service import PostService

# Todas las rutas bajo /posts; el /api/v1 lo pone api_router
router = APIRouter(prefix="/posts", tags=["posts"])

# Los errores que se documentan en /docs
NOT_FOUND = {404: {"description": "El post, la categoría o un tag no existe"}}
CONFLICT = {409: {"description": "slug repetido"}}
AUTH = {401: {"description": "Falta el token, es inválido o venció"},
        403: {"description": "Tu rol no alcanza, o el post no es tuyo"}}


# GET /posts: pública; con token, también tus borradores
@router.get("", response_model=PostPage, summary="Listar posts")
async def list_posts(
    # skip/limit, filtros, quién mira (o None) y el service
    page: PaginationParams = Depends(),
    filters: PostFilterParams = Depends(),
    viewer: User | None = Depends(get_optional_user),
    posts: PostService = Depends(get_post_service),
) -> Response:
    """Devuelve una página de posts, con filtros opcionales y el total que cumple el filtro.

    Pública. Sin token, solo los publicados; con token, también tus borradores (un admin
    ve todos). La vista anónima se cachea en Redis: el header X-Cache dice si salió de ahí."""
    # El service filtra según quién mira, y decide si va al caché
    body, source = await posts.list_json(
        # La página y quién mira
        page.skip, page.limit, viewer,
        # Los filtros, tal como llegaron en la query
        status=filters.status, category_id=filters.category_id,
        tag=filters.tag, author_id=filters.author_id,
    )
    # El JSON tal cual, con X-Cache; response_model=PostPage sigue documentando /docs
    return json_response(body, source)


# GET /posts/export: va ANTES de /{post_id}. Si fuera después, "export" llegaría a
# get_post como post_id y FastAPI respondería 422 (no es un entero).
@router.get("/export", summary="Exportar los posts a CSV", response_class=StreamingResponse,
            responses={200: {"content": {"text/csv": {}}, "description": "El CSV, en streaming"}})
async def export_posts(
    # Quién mira (o None): decide qué borradores entran; y el service
    viewer: User | None = Depends(get_optional_user),
    posts: PostService = Depends(get_post_service),
) -> StreamingResponse:
    """Descarga un CSV con los posts que puedes ver. Se manda mientras se genera: el
    servidor nunca tiene el archivo completo en memoria."""
    # El generator, el tipo y el header que hace que el navegador lo descargue
    return StreamingResponse(
        # El async generator: StreamingResponse lo recorre y manda cada pedazo
        posts.export_csv(viewer),
        media_type="text/csv",
        # attachment: el navegador lo descarga con ese nombre en vez de mostrarlo
        headers={"Content-Disposition": 'attachment; filename="posts.csv"'},
    )


# GET /posts/{id}: pública; un borrador ajeno es 404
@router.get("/{post_id}", response_model=PostResponse, summary="Obtener un post",
            responses=NOT_FOUND)
async def get_post(
    # El id de la ruta
    post_id: int,
    # Quién mira (o None) y el service
    viewer: User | None = Depends(get_optional_user),
    posts: PostService = Depends(get_post_service),
) -> Response:
    """Busca un post por su id, con su autor, su categoría y sus tags. Un borrador solo lo
    ven su autor y los admins: para los demás es un 404. Un post publicado sale de Redis
    mientras esté en el caché (X-Cache: HIT)."""
    # 404 si no existe o si no lo puedes ver
    body, source = await posts.get_visible_json(post_id, viewer)
    # El JSON tal cual, con su X-Cache
    return json_response(body, source)


# POST /posts: editor o admin
@router.post("", response_model=PostResponse, status_code=status.HTTP_201_CREATED,
             summary="Crear un post", responses={**NOT_FOUND, **CONFLICT, **AUTH})
async def create_post(
    # El body validado con PostCreate (sin author_id)
    data: PostCreate,
    # require_role devuelve al usuario: es el autor del post
    author: User = Depends(require_role(UserRole.EDITOR, UserRole.ADMIN)),
    posts: PostService = Depends(get_post_service),
) -> PostResponse:
    """Crea un post a tu nombre (editor o admin). La categoría y los tags tienen que existir."""
    # El autor viaja como argumento, no en el body
    return await posts.create(data, author)


# PUT /posts/{id}: con sesión; la propiedad la revisa el service
@router.put("/{post_id}", response_model=PostResponse, summary="Actualizar un post",
            responses={**NOT_FOUND, **CONFLICT, **AUTH})
async def update_post(
    post_id: int,
    # Solo los campos que lleguen en el body
    data: PostUpdate,
    # Quién hace el request
    current_user: User = Depends(get_current_user),
    posts: PostService = Depends(get_post_service),
) -> PostResponse:
    """Actualización parcial, solo del autor o de un admin. Publicar le pone fecha; volver a
    borrador se la quita."""
    # El service revisa la propiedad y aplica los cambios
    return await posts.update(post_id, data, current_user)


# DELETE /posts/{id}: con sesión; solo el autor o un admin
@router.delete("/{post_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Borrar un post", responses={**NOT_FOUND, **AUTH})
async def delete_post(
    post_id: int,
    # Quién hace el request
    current_user: User = Depends(get_current_user),
    posts: PostService = Depends(get_post_service),
) -> None:
    """Borra un post, solo el autor o un admin. Sus comentarios y sus tags se van con él
    (ON DELETE CASCADE), y su imagen con ellos."""
    # El service revisa la propiedad y borra
    await posts.delete(post_id, current_user)


# POST /posts/{id}/image: subir (o reemplazar) la imagen; multipart/form-data, no JSON
@router.post("/{post_id}/image", response_model=PostResponse, summary="Subir la imagen del post",
             responses={**NOT_FOUND, **AUTH, 413: {"description": "Pasa de 5 MB"},
                        415: {"description": "No es JPEG ni PNG"}})
async def upload_post_image(
    post_id: int,
    # El campo "file" del formulario; FastAPI necesita python-multipart para leerlo
    file: UploadFile = File(description="JPEG o PNG, hasta 5 MB"),
    # Quién sube y el service
    current_user: User = Depends(get_current_user),
    posts: PostService = Depends(get_post_service),
) -> PostResponse:
    """Guarda la imagen del post (solo el autor o un admin) y borra la anterior."""
    # El service valida, guarda y devuelve el post con su image_url
    return await posts.set_image(post_id, file, current_user)


# GET /posts/{id}/image: la imagen, servida desde el disco
@router.get("/{post_id}/image", response_class=FileResponse, summary="La imagen del post",
            responses={**NOT_FOUND, 200: {"content": {"image/jpeg": {}, "image/png": {}}}})
async def get_post_image(
    post_id: int,
    # Quién mira (o None) y el service
    viewer: User | None = Depends(get_optional_user),
    posts: PostService = Depends(get_post_service),
) -> FileResponse:
    """Devuelve la imagen con su Content-Type (image/png o image/jpeg) y su tamaño."""
    # FileResponse lee el archivo en partes y adivina el tipo por la extensión
    return FileResponse(await posts.get_image_path(post_id, viewer))
