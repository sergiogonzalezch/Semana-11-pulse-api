"""Los errores de negocio de la API, y la traducción de los errores de la base."""

# NoReturn: raise_duplicate siempre termina lanzando una excepción
from typing import NoReturn

# El error de SQLAlchemy cuando la base rechaza un INSERT o un UPDATE
from sqlalchemy.exc import IntegrityError


# Todas heredan de aquí: un solo handler en main.py las atrapa a todas
class PulseError(Exception):
    """La base de todos los errores de negocio de la API."""

    # El código que viaja en el JSON de error
    error_code = "PULSE_ERROR"

    # Guarda el mensaje para el JSON y para el traceback
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


# El 404 de cualquier recurso
class NotFoundError(PulseError):
    """El recurso pedido no existe."""

    error_code = "NOT_FOUND"

    # Guarda qué recurso y qué id, y arma el mensaje
    def __init__(self, resource: str, resource_id: int | str) -> None:
        self.resource = resource
        self.resource_id = resource_id
        super().__init__(f"{resource} {resource_id} no existe")


# El 409 de un valor único repetido
class DuplicateError(PulseError):
    """Ya existe un recurso con ese valor en un campo único."""

    error_code = "DUPLICATE"

    # Guarda el recurso, el campo y el valor repetido
    def __init__(self, resource: str, field: str, value: str) -> None:
        self.resource = resource
        self.field = field
        self.value = value
        # El mensaje dice qué valor ya existe
        super().__init__(f"Ya existe {resource} con {field} '{value}'")


# El 409 de un usuario con posts
class InUseError(PulseError):
    """El recurso no se puede borrar porque tiene posts."""

    error_code = "IN_USE"

    # Guarda cuántos posts impiden borrarlo
    def __init__(self, resource: str, resource_id: int, post_count: int) -> None:
        self.resource = resource
        self.resource_id = resource_id
        self.post_count = post_count
        # El mensaje dice cuántos posts tiene
        super().__init__(
            f"{resource} {resource_id} tiene {post_count} post(s): no se puede borrar"
        )


# El error de dominio para el 401
class UnauthorizedError(PulseError):
    """401: no sabemos quién eres. Falta el token, es inválido o venció, o el login falló."""

    # El código que viaja en el JSON de error
    error_code = "UNAUTHORIZED"


# El error de dominio para el 403
class ForbiddenError(PulseError):
    """403: sabemos quién eres, y no puedes hacer esto (cuenta desactivada, rol, dueño)."""

    # El código que viaja en el JSON de error
    error_code = "FORBIDDEN"


# El error de dominio para el 415
class UnsupportedMediaTypeError(PulseError):
    """415: el archivo no es de un tipo que aceptamos (o dice ser algo que no es)."""

    # El código que viaja en el JSON de error
    error_code = "UNSUPPORTED_MEDIA_TYPE"


# El error de dominio para el 413
class FileTooLargeError(PulseError):
    """413: el archivo pasa del tamaño máximo."""

    # El código que viaja en el JSON de error
    error_code = "FILE_TOO_LARGE"


# El error de dominio para el 503
class ServiceUnavailableError(PulseError):
    """503: algo de lo que depende esta ruta (Redis, para el autoguardado) no contesta."""

    # El código que viaja en el JSON de error
    error_code = "SERVICE_UNAVAILABLE"


# Cada constraint UNIQUE de la Week 7, con el recurso y el campo que protege.
# Los nombres son los de PostgreSQL (y los de la naming convention de Base).
UNIQUE_CONSTRAINTS: dict[str, tuple[str, str]] = {
    "users_email_key": ("un usuario", "email"),
    "users_username_key": ("un usuario", "username"),
    "categories_name_key": ("una categoría", "name"),
    "categories_slug_key": ("una categoría", "slug"),
    "posts_slug_key": ("un post", "slug"),
}


def raise_duplicate(exc: IntegrityError) -> NoReturn:
    """Convierte la violación de un UNIQUE conocido en DuplicateError. Lo demás sigue igual.

    El valor repetido sale del detalle del error de PostgreSQL, no del modelo: después
    de un flush fallido, leer un atributo del modelo puede necesitar la base, y la
    transacción ya no acepta consultas hasta el rollback (PendingRollbackError).
    """
    # La excepción original de asyncpg, con el nombre de la constraint
    cause = exc.orig.__cause__
    constraint = getattr(cause, "constraint_name", None)
    # Una constraint conocida: se traduce a DuplicateError
    if constraint in UNIQUE_CONSTRAINTS:
        resource, field = UNIQUE_CONSTRAINTS[constraint]
        # cause.detail: Key (email)=(ben.carter@example.com) already exists.
        value = cause.detail.split("=(", 1)[1].removesuffix(") already exists.")
        raise DuplicateError(resource, field, value) from exc  # from exc: el traceback conserva el error original
    # Cualquier otra violación sigue como estaba
    raise exc
