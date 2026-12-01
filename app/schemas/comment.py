# datetime para las fechas; las piezas de pydantic; el autor resumido
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.user import UserSummary


# El body de POST /posts/{id}/comments
class CommentCreate(BaseModel):
    """Lo que el cliente manda al comentar un post."""

    # Quita espacios y rechaza campos que no existen (user_id incluido)
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    content: str = Field(min_length=1, max_length=2000, examples=["Great write-up!"])
    # Sin user_id: el autor del comentario es quien manda el token.


# El body de PUT /comments/{id}
class CommentUpdate(BaseModel):
    """Solo se puede editar el texto."""

    # Las mismas reglas: un campo de más es un 422
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    content: str = Field(min_length=1, max_length=2000)


# La respuesta: se arma desde el modelo Comment
class CommentResponse(BaseModel):
    """Lo que la API devuelve de un comentario."""

    model_config = ConfigDict(from_attributes=True)

    # El comentario, su post y su autor (sin el hash)
    id: int
    post_id: int
    content: str
    author: UserSummary
    # Cuándo se creó y cuándo se editó
    created_at: datetime
    updated_at: datetime
