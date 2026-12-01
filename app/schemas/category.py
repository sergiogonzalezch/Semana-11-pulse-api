# datetime para created_at
from datetime import datetime

# Los modelos de Pydantic, su configuración y las opciones por campo
from pydantic import BaseModel, ConfigDict, Field

# Un slug: minúsculas y números, separados por un guion
SLUG_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"


# El body de POST /categories
class CategoryCreate(BaseModel):
    """Lo que el cliente manda al crear una categoría."""

    # Quita espacios de los strings y rechaza campos que no existen
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    # El nombre y el slug, únicos en la base; la descripción, opcional
    name: str = Field(min_length=2, max_length=100, examples=["Testing"])
    slug: str = Field(max_length=100, pattern=SLUG_PATTERN, examples=["testing"])
    description: str | None = Field(default=None, max_length=500,
                                    examples=["Unit, integration and end-to-end tests."])


# La categoría anidada dentro de un post
class CategorySummary(BaseModel):
    """La versión corta de una categoría, anidada dentro de cada post."""

    # Se arma desde el objeto Category, leyendo sus atributos
    model_config = ConfigDict(from_attributes=True)

    # Lo justo para mostrarla en un post
    id: int
    name: str
    slug: str


# La respuesta de las rutas de /categories
class CategoryResponse(BaseModel):
    """Lo que la API devuelve de una categoría, con cuántos posts tiene."""

    # Los datos de la categoría
    id: int
    name: str
    slug: str
    description: str | None
    # created_at, y cuántos posts la usan (lo calcula el repository)
    created_at: datetime
    post_count: int
