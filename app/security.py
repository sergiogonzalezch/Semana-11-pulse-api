"""Contraseñas (bcrypt con pwdlib) y tokens (JWT con PyJWT)."""

# asyncio para el thread; uuid para el jti; datetime para iat y exp; Any para los claims
import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

# PyJWT firma y verifica; pwdlib hashea con bcrypt
import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.bcrypt import BcryptHasher

# La clave, el algoritmo y las duraciones salen de Settings
from app.config import settings

# --- Contraseñas ------------------------------------------------------------------------

# bcrypt con costo 12 (el default de pwdlib): 2^12 rondas, unos 250 ms por hash en una laptop.
# Si algún día cambias de algoritmo, agregas el nuevo PRIMERO en la tupla y dejas bcrypt
# después: los hashes viejos se siguen verificando y verify_and_update los reemplaza.
password_hash = PasswordHash((BcryptHasher(rounds=12),))


# bcrypt es lento a propósito, y es CPU, no una espera de red: dentro de un async def
# congelaría el event loop (la trampa de la Week 8). asyncio.to_thread lo manda a un
# thread, y como bcrypt suelta el GIL mientras calcula, varios hashes corren a la vez.


async def hash_password(password: str) -> str:
    """Devuelve el hash, con el algoritmo, el costo y un salt nuevo adentro: $2b$12$..."""
    # El hash corre en un thread; el await espera sin bloquear
    return await asyncio.to_thread(password_hash.hash, password)


async def verify_password(password: str, hashed_password: str) -> bool:
    """True si la contraseña corresponde al hash. Lee el salt y el costo del propio hash."""
    # La verificación también es bcrypt: también va a un thread
    return await asyncio.to_thread(password_hash.verify, password, hashed_password)


# --- Tokens -----------------------------------------------------------------------------

# Los dos tipos de token, para el claim type
ACCESS = "access"
REFRESH = "refresh"


def _encode(claims: dict[str, Any], lifetime: timedelta) -> tuple[str, datetime]:
    """Firma los claims con la clave del .env, con iat (emitido) y exp (vence) en UTC."""
    # La hora de emisión, en UTC, y la de vencimiento
    issued_at = datetime.now(UTC)
    expires_at = issued_at + lifetime
    # Los claims de cada token, más iat y exp (PyJWT los pasa a epoch)
    payload = {**claims, "iat": issued_at, "exp": expires_at}
    # Firma con la clave del .env y el algoritmo fijo
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_at


def create_access_token(user_id: int, role: str) -> str:
    """El token de cada request. sub va como string: PyJWT rechaza un sub numérico."""
    # Quién es, su rol y el tipo; vence en los minutos de Settings
    token, _ = _encode(
        {"sub": str(user_id), "role": role, "type": ACCESS},
        timedelta(minutes=settings.access_token_expire_minutes),
    )
    return token


def create_refresh_token(user_id: int) -> tuple[str, str, datetime]:
    """El token para pedir tokens nuevos. Devuelve el token, su jti y cuándo vence.

    jti (JWT ID) es un id único por token: es lo que la base guarda para poder revocarlo.
    """
    # Un id aleatorio para este refresh token
    jti = uuid.uuid4().hex
    # Quién es, el tipo y el jti; vence en los días de Settings
    token, expires_at = _encode(
        {"sub": str(user_id), "type": REFRESH, "jti": jti},
        timedelta(days=settings.refresh_token_expire_days),
    )
    # El token para el cliente; el jti y el vencimiento, para la base
    return token, jti, expires_at


def decode_token(token: str, expected_type: str) -> dict[str, Any]:
    """Verifica la firma, el algoritmo, exp y el tipo. Devuelve los claims.

    Si algo no cuadra lanza jwt.InvalidTokenError o una de sus subclases
    (ExpiredSignatureError, InvalidSignatureError, InvalidAlgorithmError, DecodeError...).
    """
    # Verifica firma y exp, y exige los cuatro claims
    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],  # nunca el alg que dice el token: el nuestro
        options={"require": ["sub", "type", "iat", "exp"]},
    )
    if expected_type == REFRESH and "jti" not in payload:
        raise jwt.MissingRequiredClaimError("jti")
    if payload["type"] != expected_type:
        raise jwt.InvalidTokenError(
            f"se esperaba un token {expected_type} y llegó uno {payload['type']}"
        )
    # Todo cuadra: los claims del token
    return payload
