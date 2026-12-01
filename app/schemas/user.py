# datetime para las fechas; Enum para los roles; Annotated para el tipo Password
from datetime import datetime
from enum import Enum
from typing import Annotated

# Los modelos de Pydantic, los validadores y las restricciones de texto
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
)


# Los tres roles del CHECK de la Week 7: otro valor es un 422
class UserRole(str, Enum):
    ADMIN = "admin"
    EDITOR = "editor"
    USER = "user"


def check_password_bytes(password: str) -> str:
    """bcrypt solo usa los primeros 72 bytes, y pwdlib rechaza los que pasan de ahí.

    Son bytes, no caracteres: una ñ ocupa 2 y un emoji 4. Por eso max_length no alcanza.
    """
    # Se cuentan los bytes en UTF-8, no los caracteres
    if len(password.encode("utf-8")) > 72:
        raise ValueError("no puede pasar de 72 bytes (el límite de bcrypt)")
    # Cabe: pasa sin cambios
    return password


# Una contraseña: mínimo 8 caracteres, máximo 72 bytes, y sin quitarle espacios (el
# str_strip_whitespace de los schemas la cambiaría: " secreto" se guardaría como "secreto").
Password = Annotated[
    str,
    StringConstraints(strip_whitespace=False, min_length=8),
    AfterValidator(check_password_bytes),
]


# El body de POST /users: lo usa un admin, con cualquier rol
class UserCreate(BaseModel):
    """Lo que el cliente manda al crear un usuario."""

    # Quita espacios de los strings y rechaza campos que no existen
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    # username: minúsculas, números y guion bajo, de 3 a 50
    username: str = Field(min_length=3, max_length=50, pattern=r"^[a-z0-9_]+$",
                          description="Minúsculas, números y guion bajo",
                          examples=["mia_lopez"])
    # Un email válido, y el rol con user por default
    email: EmailStr = Field(max_length=255, examples=["mia.lopez@example.com"])
    role: UserRole = UserRole.USER
    # Entra en texto plano (por HTTPS en producción) y nunca sale: se guarda solo su hash.
    password: Password = Field(examples=["correct-horse-battery"])


# El body de POST /auth/register
class UserRegister(BaseModel):
    """Lo que manda quien se registra solo. Sin role: el registro público siempre crea un user.

    extra="forbid": un {"role": "admin"} en el body es un 422, no un admin nuevo.
    """

    # Un role en el body es un campo de más: 422
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    # Las mismas reglas de username que al crear
    username: str = Field(min_length=3, max_length=50, pattern=r"^[a-z0-9_]+$",
                          description="Minúsculas, números y guion bajo",
                          examples=["nora_quinn"])
    # El email y la contraseña, con el tipo Password
    email: EmailStr = Field(max_length=255, examples=["nora.quinn@example.com"])
    password: Password = Field(examples=["correct-horse-battery"])


# El body de PUT /users/{id}
class UserUpdate(BaseModel):
    """Lo que el cliente manda al actualizar: todo opcional. El username no cambia."""

    # Las mismas reglas que al crear
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    # Cada campo es opcional: solo cambia lo que se manda
    email: EmailStr | None = Field(default=None, max_length=255)
    role: UserRole | None = None
    is_active: bool | None = None

    # Mandar null no borra el campo: se rechaza
    @field_validator("email", "role", "is_active")
    @classmethod
    def not_null(cls, v: object) -> object:
        # null explícito: un 422 con el motivo
        if v is None:
            raise ValueError("no puede ser null: si no quieres cambiarlo, no lo mandes")
        # Un valor real pasa sin cambios
        return v


# El autor anidado en un post o un comentario
class UserSummary(BaseModel):
    """La versión corta de un usuario, anidada como autor de un post o un comentario."""

    # Se arma desde el objeto User, leyendo sus atributos
    model_config = ConfigDict(from_attributes=True)

    # Solo el id y el username: lo que se ve como autor
    id: int
    username: str


# La respuesta de las rutas de usuarios y de /auth/me
class UserResponse(BaseModel):
    """Lo que la API devuelve de un usuario. Se arma directo desde el modelo User.

    Sin hashed_password: from_attributes copia solo los campos que están aquí.
    """

    # Se arma desde el modelo, con los campos que se declaran abajo
    model_config = ConfigDict(from_attributes=True)

    # Los datos públicos del usuario: el hash no está en la lista
    id: int
    username: str
    email: str
    role: UserRole
    is_active: bool
    # Cuándo se creó y cuándo se editó
    created_at: datetime
    updated_at: datetime
