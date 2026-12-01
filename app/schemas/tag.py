# El modelo de Pydantic y su configuración
from pydantic import BaseModel, ConfigDict


# El tag anidado dentro de un post
class TagSummary(BaseModel):
    """Un tag, anidado dentro de cada post."""

    # Se arma desde el objeto Tag, leyendo sus atributos
    model_config = ConfigDict(from_attributes=True)

    # El id, el nombre y el slug
    id: int
    name: str
    slug: str
