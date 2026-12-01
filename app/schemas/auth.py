# El schema de las respuestas y del body
from pydantic import BaseModel


class Token(BaseModel):
    """La respuesta del login y del refresh. Los nombres los fija OAuth2 (RFC 6749): Swagger
    los espera así."""

    # El par de tokens y su tipo
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # siempre bearer


class RefreshRequest(BaseModel):
    """El body de /auth/refresh y /auth/logout."""

    # El refresh token que se quiere renovar o revocar
    refresh_token: str
