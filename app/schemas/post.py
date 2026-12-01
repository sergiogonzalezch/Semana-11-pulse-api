# datetime para las fechas; Enum para el estado
from datetime import datetime
from enum import Enum

# Los modelos de Pydantic, su configuración, la validación por campo y los campos calculados
from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

# Los schemas anidados del post: categoría, tags y autor
from app.schemas.category import SLUG_PATTERN, CategorySummary
from app.schemas.tag import TagSummary
from app.schemas.user import UserSummary


# Los dos estados del CHECK de la Week 7
class PostStatus(str, Enum):
    DRAFT = "draft"
    PUBLISHED = "published"


def clean_tags(tags: list[str]) -> list[str]:
    """Minúsculas, sin espacios y sin repetidos, conservando el orden."""
    # La lista de salida, y cada tag en el orden en que llegó
    cleaned: list[str] = []
    for tag in tags:
        # Normaliza cada uno: sin espacios y en minúsculas
        slug = tag.strip().lower()
        # Se queda con los no vacíos que no estaban ya
        if slug and slug not in cleaned:
            cleaned.append(slug)
    # La lista limpia, en el orden original
    return cleaned


# El body de POST /posts
class PostCreate(BaseModel):
    """Lo que el cliente manda al crear un post."""

    # Quita espacios de los strings y rechaza campos que no existen
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    # Título, slug y contenido, con sus límites
    title: str = Field(min_length=3, max_length=200, examples=["Testing Async Endpoints"])
    slug: str = Field(max_length=200, pattern=SLUG_PATTERN, examples=["testing-async-endpoints"])
    content: str = Field(min_length=1, examples=["Full article text."])
    # El resumen es opcional; un post nuevo es borrador si no se dice otra cosa
    excerpt: str | None = Field(default=None, max_length=500)
    status: PostStatus = PostStatus.DRAFT
    # Sin author_id: el autor es quien manda el token. Si viajara en el body, cualquier
    # editor podría publicar a nombre de otro. extra="forbid" lo rechaza con un 422.
    # La categoría es opcional
    category_id: int | None = Field(default=None, examples=[1])
    # Los tags, hasta 10 slugs
    tags: list[str] = Field(default_factory=list, max_length=10,
                            description="Slugs de tags que ya existen", examples=[["python"]])

    # Normaliza los tags: minúsculas, sin repetidos
    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, v: list[str]) -> list[str]:
        return clean_tags(v)


# El body de PUT /posts/{id}
class PostUpdate(BaseModel):
    """Lo que el cliente manda al actualizar: todo opcional."""

    # Las mismas reglas que al crear
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    # Cada campo es opcional: solo cambia lo que se manda
    title: str | None = Field(default=None, min_length=3, max_length=200)
    slug: str | None = Field(default=None, max_length=200, pattern=SLUG_PATTERN)
    content: str | None = Field(default=None, min_length=1)
    # El resumen y el estado
    excerpt: str | None = Field(default=None, max_length=500)
    status: PostStatus | None = None
    category_id: int | None = None  # null = quitarle la categoría
    # Los tags, si llegan, reemplazan a los anteriores
    tags: list[str] | None = Field(default=None, max_length=10)

    # Mandar null en estos campos no borra nada: se rechaza
    @field_validator("title", "slug", "content", "status", "tags")
    @classmethod
    def not_null(cls, v: object) -> object:
        # null explícito: un 422 con el motivo
        if v is None:
            raise ValueError("no puede ser null: si no quieres cambiarlo, no lo mandes")
        # Un valor real pasa sin cambios
        return v

    # Normaliza los tags: minúsculas, sin repetidos
    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, v: list[str]) -> list[str]:
        return clean_tags(v)


# La respuesta de las rutas de /posts
class PostResponse(BaseModel):
    """Lo que la API devuelve de un post, con su autor, su categoría y sus tags anidados."""

    # Se arma desde el modelo Post, con sus relaciones ya cargadas
    model_config = ConfigDict(from_attributes=True)

    # Los campos del post
    id: int
    title: str
    slug: str
    content: str
    excerpt: str | None
    status: PostStatus
    published_at: datetime | None
    # El autor, la categoría y los tags, anidados
    author: UserSummary
    category: CategorySummary | None
    tags: list[TagSummary]
    # Cuándo se creó y cuándo se editó
    created_at: datetime
    updated_at: datetime
    # El nombre del archivo se lee del modelo, pero no sale en el JSON (exclude=True)
    image_filename: str | None = Field(default=None, exclude=True)

    # Lo que sí sale: la URL de la imagen, o null si el post no tiene
    @computed_field
    @property
    def image_url(self) -> str | None:
        # La ruta que la sirve; el nombre del archivo en disco no se expone
        return f"/api/v1/posts/{self.id}/image" if self.image_filename else None


# La respuesta de GET /posts
class PostPage(BaseModel):
    """Una página del listado de posts, con su metadata (el TaskPage de la Week 6)."""

    # La página de posts y el total que cumple los filtros
    items: list[PostResponse]
    total: int
    # Lo que pidió el cliente: cuántos saltar y cuántos traer
    skip: int
    limit: int
