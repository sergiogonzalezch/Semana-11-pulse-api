"""Quién puede qué: el status de cada ruta para cada rol, contra la API corriendo.

No cambia ningún dato. Las escrituras van con un body vacío o con los mismos valores que
ya tienen. Un 422 quiere decir "lo frenó la validación del body". Ojo con el orden: el rol
(require_role, una dependencia) se revisa ANTES de validar el body; la propiedad (en el
service) se revisa DESPUÉS. Por eso un body inválido da 422 aunque el comentario no sea tuyo.

Manda más requests por minuto que el límite del rate limiter: levanta la API con límites altos.
1. Arranca la API:   RATE_LIMIT_PER_MINUTE=1000 LOGIN_RATE_LIMIT_PER_MINUTE=1000 uv run uvicorn app.main:app
2. En otra terminal: uv run python -m scripts.access_matrix
"""

# sys para la URL; httpx para los requests
import sys

import httpx

# La URL de la API: el primer argumento, o localhost:8000
BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
DEV_PASSWORD = "pulse-dev-2026"  # la contraseña de desarrollo del seed (ver README)

# Las cinco columnas de la tabla, y el rol de cada una
VIEWERS = ["anónimo", "kai_tanaka", "chloe_kim", "ben_carter", "ana_garcia"]
ROLES = {"anónimo": "", "kai_tanaka": "user", "chloe_kim": "editor",
         "ben_carter": "editor", "ana_garcia": "admin"}

# El texto actual del comentario 1 (de kai_tanaka): mandarlo igual no cambia nada.
COMMENT_1 = "Great write-up, thanks for sharing."

# (método, ruta, body, qué se prueba). El post 1 es de ben_carter; el 28 es un borrador de
# ben_carter; el comentario 1 es de kai_tanaka.
PROBES = [
    ("GET", "/api/v1/posts?status=draft", None, "borradores que ves (total)"),
    ("GET", "/api/v1/posts/28", None, "un borrador de ben"),
    ("GET", "/api/v1/posts/1", None, "un post publicado"),
    ("POST", "/api/v1/posts", {}, "crear un post"),
    ("PUT", "/api/v1/posts/1", {}, "editar el post 1 (de ben)"),
    ("POST", "/api/v1/posts/1/comments", {}, "comentar"),
    ("PUT", "/api/v1/comments/1", {"content": COMMENT_1}, "editar el comentario 1 (de kai)"),
    ("PUT", "/api/v1/comments/1", {}, "lo mismo, con body vacío"),
    ("POST", "/api/v1/categories", {}, "crear una categoría"),
    ("GET", "/api/v1/users", None, "listar usuarios"),
    ("GET", "/api/v1/auth/me", None, "quién soy"),
]


# Los refresh tokens que abre el script, para cerrarlos al final
refresh_tokens: list[str] = []


# El header con el token de un usuario (vacío para el anónimo)
def login(client: httpx.Client, username: str) -> dict[str, str]:
    if username == "anónimo":
        return {}
    # El login: form data con la contraseña de desarrollo
    response = client.post("/api/v1/auth/token",
                           data={"username": username, "password": DEV_PASSWORD})
    # Si el login falla, el script se detiene
    response.raise_for_status()
    # Guarda el refresh token, y devuelve el header con el access token
    refresh_tokens.append(response.json()["refresh_token"])
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# Lo que se muestra en cada celda: el status (y el total de borradores)
def cell(response: httpx.Response, path: str) -> str:
    if response.status_code == 200 and "status=draft" in path:
        return f"200 ({response.json()['total']})"
    # Cualquier otra celda: solo el status
    return str(response.status_code)


def main() -> None:
    # Un cliente para todo el script
    with httpx.Client(base_url=BASE_URL) as client:
        # El header de cada columna, con un login por usuario
        headers = {viewer: login(client, viewer) for viewer in VIEWERS}
        # Los dos renglones del encabezado: usuarios y roles
        print(f"{'':34}" + "".join(f"{viewer:>12}" for viewer in VIEWERS))
        print(f"{'':34}" + "".join(f"{ROLES[viewer]:>12}" for viewer in VIEWERS))
        # Cada fila: el mismo request con el token de cada columna
        for method, path, body, label in PROBES:
            row = [cell(client.request(method, path, json=body, headers=headers[viewer]), path)
                   for viewer in VIEWERS]
            # La fila, alineada
            print(f"{label:<34}" + "".join(f"{value:>12}" for value in row))
        for refresh_token in refresh_tokens:  # cerrar las sesiones que abrió
            client.post("/api/v1/auth/logout", json={"refresh_token": refresh_token})


# Solo corre main si se ejecuta el script, no si se importa
if __name__ == "__main__":
    main()
