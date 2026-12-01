"""Las reglas de propiedad: quién puede modificar un recurso que tiene dueño."""

# El 403, los modelos y los Enums de estado y de rol
from app.exceptions import ForbiddenError
from app.models import Post, User
from app.schemas.post import PostStatus
from app.schemas.user import UserRole


# ¿Quién puede ver este post? viewer es None si no hay sesión
def can_view_post(post: Post, viewer: User | None) -> bool:
    """Un post publicado lo ve cualquiera; un borrador, solo su autor y los admins."""
    # Publicado: lo ve cualquiera, con o sin sesión
    if post.status == PostStatus.PUBLISHED:
        return True
    # Borrador: solo con sesión, y siendo admin o su autor
    return viewer is not None and (viewer.role == UserRole.ADMIN or viewer.id == post.author_id)


# ¿Quién puede modificar un recurso con dueño?
def ensure_owner_or_admin(owner_id: int, user: User, resource: str) -> None:
    """El dueño del recurso o un admin. Cualquier otro, aunque sea editor: 403.

    Va en el service y no en el router: para saber quién es el dueño hay que leer el
    recurso, y el service ya lo lee (y responde 404 si no existe, antes que 403).
    """
    # Ni admin ni dueño: 403
    if user.role != UserRole.ADMIN and owner_id != user.id:
        raise ForbiddenError(f"Solo el autor o un admin puede modificar {resource}")
