# datetime para la hora del último guardado
from datetime import datetime

# Los modelos de Pydantic, su configuración y las opciones de cada campo
from pydantic import BaseModel, ConfigDict, Field


# El body de PUT /autosave
class AutosaveUpdate(BaseModel):
    """Lo que el editor manda mientras escribe. Todo opcional: solo cambia lo que llega."""

    # Quita espacios de los strings y rechaza campos que no existen
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    # El título y el texto, con los límites de un post
    title: str | None = Field(default=None, max_length=200, examples=["Caching With Redis"])
    content: str | None = Field(default=None, examples=["First paragraph."])
    # El post que está editando; sin él, es un post nuevo
    post_id: int | None = Field(default=None, examples=[1])


# La respuesta de GET y PUT /autosave
class AutosaveResponse(BaseModel):
    """El borrador guardado, cuándo se guardó y en cuántos segundos vence."""

    # Lo que se escribió hasta ahora (lo que nunca se mandó, null)
    title: str | None = None
    content: str | None = None
    post_id: int | None = None
    # Cuándo se guardó por última vez, y los segundos que le quedan (el TTL de la key)
    saved_at: datetime
    expires_in: int
