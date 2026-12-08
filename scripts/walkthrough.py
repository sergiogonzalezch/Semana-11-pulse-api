"""El recorrido completo de la API, contra el servidor corriendo. Crea sus datos y los borra.

Inicia sesión con cuatro usuarios del seed (la contraseña de desarrollo del README) y con
una cuenta nueva. Abre un WebSocket, sube una imagen, descarga el CSV, mira el caché con
X-Cache, invalida keys con las escrituras y llena y borra un autosave. Al terminar borra lo
que creó y cierra las sesiones que abrió, así que se puede correr otra vez.

Sin Redis, los pasos de caché no exigen HIT y el autosave comprueba el 503: el resto
funciona igual.

El recorrido manda decenas de requests en segundos: levanta la API con límites altos.
1. Arranca la API:   RATE_LIMIT_PER_MINUTE=1000 LOGIN_RATE_LIMIT_PER_MINUTE=1000 uv run uvicorn app.main:app
2. En otra terminal: uv run python -m scripts.walkthrough
   (otra URL:        uv run python -m scripts.walkthrough http://localhost:8001)
"""

# base64 y json para adulterar un token; sys para la URL y el código de salida
import base64
import json
import sys
# struct y zlib arman un PNG de verdad para subirlo
import struct
import zlib
# El tipo de la función show
from collections.abc import Callable

# El cliente HTTP, y el cliente de WebSocket (síncrono) con su error de handshake
import httpx
from websockets.exceptions import InvalidStatus
from websockets.sync.client import ClientConnection, connect

# La URL de la API: el primer argumento, o localhost:8000
BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
DEV_PASSWORD = "pulse-dev-2026"  # la contraseña de desarrollo del seed (ver README)
# La contraseña de la cuenta que crea el recorrido
NORA_PASSWORD = "correct-horse-battery"

# Los ids que se crean (usuario, categoría, post, comentario), para las rutas
ids: dict[str, int] = {}
tokens: dict[str, dict[str, str]] = {}  # usuario -> {"access": ..., "refresh": ...}
# Los contadores del resumen final
passed = 0
total = 0


# Cada argumento describe la petición y lo que se espera de ella
def step(
    number: int,
    method: str,
    path: str,
    expected: int,
    body: dict | None = None,
    as_user: str | None = None,
    token: str | None = None,
    form: dict | None = None,
    files: dict | None = None,
    show: Callable[[dict | list], str] | None = None,
    save: str | None = None,
    cache: str | None = None,
) -> dict | list | None:
    """Una petición: imprime lo que devolvió y falla si el status no es el esperado.

    Con `cache`, además se exige que X-Cache diga lo indicado (HIT, MISS o BYPASS)."""
    # Los contadores son globales: se actualizan aquí
    global passed, total
    # Rellena {user}, {post}... con los ids guardados
    path = path.format(**ids)
    headers = {}
    # El token sale del usuario indicado, o se pasa directo
    if as_user is not None:
        token = tokens[as_user]["access"]
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    # La petición: JSON en body, form data en form, archivos en files (multipart)
    response = httpx.request(method, BASE_URL + path, json=body, data=form, files=files,
                             headers=headers)
    # Sin contenido (un 204): None. JSON: el dict. Otra cosa (imagen, CSV): la respuesta
    if not response.content:
        data = None
    elif response.headers.get("content-type", "").startswith("application/json"):
        data = response.json()
    else:
        data = response
    # Lo que diga X-Cache, si el paso lo revisa
    x_cache = response.headers.get("x-cache")
    # Qué se imprime: el texto, el código de error o lo que pida show
    if isinstance(data, httpx.Response) and response.status_code >= 400:
        detail = data.text  # un error que no es JSON: se muestra tal cual
    elif response.status_code >= 400 and isinstance(data, dict):
        if isinstance(data.get("detail"), list):
            detail = data["detail"][0]["type"]  # 422: el primer error de validación
        else:
            detail = data.get("error_code", "")
    else:
        detail = show(data) if show and data is not None else ""
    if cache is not None:
        detail += f" X-Cache={x_cache}"
    # ¿Llegó el status esperado (y el caché esperado)? Se cuenta
    ok = response.status_code == expected and (cache is None or x_cache == cache)
    passed += ok
    total += 1
    # Quién hizo la petición, para la columna del medio
    who = f"[{as_user or ('token' if token else 'anónimo')}]"
    if response.status_code != expected:
        mark = f"   <-- ESPERABA {expected}"
    elif cache is not None and x_cache != cache:
        mark = f"   <-- ESPERABA X-Cache {cache}"
    else:
        mark = ""
    # Una línea por paso
    print(f"{number:>2}. {method:<6} {path:<38} {who:<13} -> {response.status_code} {detail}{mark}")
    # Guarda el id creado; si el paso falló, no tiene sentido seguir
    if save:
        if not ok:
            sys.exit(f"El paso {number} no creó nada, y los siguientes dependen de él")
        ids[save] = data["id"]
    return data


# Un login de OAuth2 (form data) que guarda los dos tokens
def login(number: int, username: str, password: str = DEV_PASSWORD, expected: int = 200) -> None:
    data = step(number, "POST", "/api/v1/auth/token", expected,
                form={"username": username, "password": password},
                show=lambda d: f"token_type={d['token_type']} refresh_token=sí")
    # Solo un login que debía pasar guarda tokens
    if expected == 200:
        if not isinstance(data, dict) or "access_token" not in data:
            sys.exit(f"El paso {number} no devolvió tokens, y los siguientes dependen de ellos")
        tokens[username] = {"access": data["access_token"], "refresh": data["refresh_token"]}


def forged(token: str) -> str:
    """El mismo token con role=admin en el payload y la firma original."""
    # Separa las tres partes y decodifica el payload
    header, payload, signature = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    # Cambia el rol y vuelve a codificar, sin relleno
    claims["role"] = "admin"
    new = base64.urlsafe_b64encode(json.dumps(claims, separators=(",", ":")).encode())
    # Header original, payload cambiado, firma original
    return f"{header}.{new.rstrip(b'=').decode()}.{signature}"


def subject(token: str) -> int:
    """El `sub` (el id del usuario) que va en el payload de un access token."""
    payload = token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return int(claims["sub"])


def ws_url(token: str) -> str:
    # http:// se vuelve ws://; el access token va en la query string
    return BASE_URL.replace("http", "ws", 1) + f"/api/v1/ws/notifications?token={token}"


def ws_hello(number: int, websocket: ClientConnection, as_user: str) -> None:
    """El primer mensaje del WebSocket: quién eres y cuántas tienes sin leer."""
    # Los contadores son globales: se actualizan aquí
    global passed, total
    total += 1
    hello = json.loads(websocket.recv(timeout=5))
    # Lo esperado: el saludo "connected"
    ok = hello["type"] == "connected"
    passed += ok
    print(f"{number:>2}. {'WS':<6} {'/api/v1/ws/notifications':<38} {f'[{as_user}]':<13} -> "
          f"{hello['type']} unread={hello.get('unread')}{'' if ok else '   <-- ESPERABA connected'}")


def ws_rejected(number: int, token: str) -> None:
    """Un token que no sirve: el servidor tiene que rechazar el handshake."""
    # Los contadores son globales: se actualizan aquí
    global passed, total
    total += 1
    try:
        # Si conecta, el paso falló: se cierra en el acto
        with connect(ws_url(token)):
            result, ok = "conectado", False
    # El rechazo llega como un status HTTP del handshake
    except InvalidStatus as exc:
        result, ok = f"rechazado HTTP {exc.response.status_code}", True
    passed += ok
    print(f"{number:>2}. {'WS':<6} {'/api/v1/ws/notifications':<38} {'[token]':<13} -> "
          f"{result}{'' if ok else '   <-- ESPERABA rechazo'}")


def ws_receive(number: int, websocket: ClientConnection, as_user: str) -> None:
    """Espera la siguiente notificación (hasta 5 segundos) y la muestra."""
    # Los contadores son globales: se actualizan aquí
    global passed, total
    total += 1
    message = json.loads(websocket.recv(timeout=5))
    # Lo esperado: una notificación de comentario nuevo
    ok = message["type"] == "notification" and message["data"]["kind"] == "new_comment"
    passed += ok
    data = message.get("data", {})
    print(f"{number:>2}. {'WS':<6} {'(mensaje del servidor)':<38} {f'[{as_user}]':<13} -> "
          f"{data.get('kind')} de {data.get('actor', {}).get('username')}"
          f"{'' if ok else '   <-- ESPERABA new_comment'}")


def tiny_png() -> bytes:
    """Un PNG real de 1x1 píxel, armado a mano: firma, IHDR, IDAT e IEND."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        # Largo, tipo, datos y CRC de cada bloque
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    # 1x1, 8 bits, RGB; una fila: filtro 0 y un píxel rojo
    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def main() -> None:
    # La API está arriba y la base contesta; Redis puede estar o no (Week 11)
    health = step(1, "GET", "/", 200,
                  show=lambda d: f"database={d['database']} redis={d['redis']}")
    redis_up = isinstance(health, dict) and health.get("redis") == "ok"

    # Login: un usuario por rol, y los que fallan.
    login(2, "ana_garcia")
    login(3, "chloe_kim")
    login(4, "kai_tanaka")
    # Contraseña equivocada, usuario inexistente y cuenta inactiva
    login(5, "kai_tanaka", "wrong-password", expected=401)
    login(6, "nobody", expected=401)
    login(7, "lena_novak", expected=403)
    step(8, "POST", "/api/v1/auth/token", 422,
         {"username": "chloe_kim", "password": DEV_PASSWORD})  # JSON en vez de form
    # Quién soy: con token, sin token y con un token adulterado
    step(9, "GET", "/api/v1/auth/me", 200, as_user="chloe_kim",
         show=lambda d: f"username={d['username']} role={d['role']}")
    step(10, "GET", "/api/v1/auth/me", 401)
    step(11, "GET", "/api/v1/auth/me", 401, token=forged(tokens["chloe_kim"]["access"]))

    # Registro: siempre con rol user.
    # Los datos de la cuenta nueva
    nora = {"username": "nora_quinn", "email": "nora.quinn@example.com",
            "password": NORA_PASSWORD}
    # Se registra (y se guarda su id), se repite (409) y se intenta con role (422)
    step(12, "POST", "/api/v1/auth/register", 201, nora,
         show=lambda d: f"username={d['username']} role={d['role']}", save="user")
    step(13, "POST", "/api/v1/auth/register", 409, {**nora, "email": "nora.q@example.com"})
    step(14, "POST", "/api/v1/auth/register", 422,
         {**nora, "username": "nora_admin", "role": "admin"})
    # nora inicia sesión: es user
    login(15, "nora_quinn", NORA_PASSWORD)

    # Roles: admin para users y categories, editor o admin para crear posts.
    # nora no puede listar usuarios; ana la hace editora
    step(16, "GET", "/api/v1/users", 403, as_user="nora_quinn")
    step(17, "PUT", "/api/v1/users/{user}", 200, {"role": "editor"}, as_user="ana_garcia",
         show=lambda d: f"role={d['role']}")
    # Una categoría: chloe no puede, ana sí (se guarda su id)
    step(18, "POST", "/api/v1/categories", 403, {"name": "Testing", "slug": "testing"},
         as_user="chloe_kim")
    step(19, "POST", "/api/v1/categories", 201, {"name": "Testing", "slug": "testing"},
         as_user="ana_garcia", show=lambda d: f"slug={d['slug']}", save="category")
    # El post de prueba, publicado, en la categoría nueva
    post = {
        "title": "Testing Endpoints With Pytest",
        "slug": "testing-endpoints-with-pytest",
        "content": "Full article text.",
        "status": "published",
        "category_id": ids["category"],
        "tags": ["testing", "python"],
    }
    # kai es user: no puede crear posts
    step(20, "POST", "/api/v1/posts", 403, post, as_user="kai_tanaka")
    # El token de nora todavía dice role=user, pero el rol se lee de la base: ya es editor.
    step(21, "POST", "/api/v1/posts", 201, post, as_user="nora_quinn", save="post",
         show=lambda d: f"author={d['author']['username']} status={d['status']}")
    # Con author_id en el body (422), repetido (409) y con un tag que no existe (404)
    step(22, "POST", "/api/v1/posts", 422, {**post, "slug": "as-ana", "author_id": 1},
         as_user="nora_quinn")
    step(23, "POST", "/api/v1/posts", 409, post, as_user="nora_quinn")
    step(24, "POST", "/api/v1/posts", 404, {**post, "slug": "kotlin-post", "tags": ["kotlin"]},
         as_user="nora_quinn")

    # Propiedad: el autor o un admin. Los borradores, solo para ellos.
    # chloe no puede editar el post de nora; nora sí, y lo pasa a borrador
    step(25, "PUT", "/api/v1/posts/{post}", 403, {"title": "Chloe Was Here"},
         as_user="chloe_kim")
    step(26, "PUT", "/api/v1/posts/{post}", 200, {"status": "draft"}, as_user="nora_quinn",
         show=lambda d: f"status={d['status']}")
    # El borrador: invisible sin sesión, visible para un admin
    step(27, "GET", "/api/v1/posts/{post}", 404)
    step(28, "GET", "/api/v1/posts?status=draft", 200, as_user="ana_garcia",
         show=lambda d: f"total={d['total']}")
    # ana lo vuelve a publicar
    step(29, "PUT", "/api/v1/posts/{post}", 200, {"status": "published"}, as_user="ana_garcia",
         show=lambda d: f"status={d['status']}")

    # El caché de lectura: la primera lectura es MISS, la segunda HIT. Sin Redis no hay
    # HIT posible, así que no se exige el header (X-Cache sale MISS igual).
    cached = (lambda source: source if redis_up else None)
    step(30, "GET", "/api/v1/posts/{post}", 200, as_user="kai_tanaka",
         cache=cached("MISS"), show=lambda d: f"title={d['title']}")
    step(31, "GET", "/api/v1/posts/{post}", 200, as_user="kai_tanaka", cache=cached("HIT"))
    # Una escritura (PUT del título) borra el post del caché: la siguiente lectura es MISS.
    step(32, "PUT", "/api/v1/posts/{post}", 200,
         {"title": "Testing Endpoints With Pytest (edited)"}, as_user="nora_quinn",
         show=lambda d: f"title={d['title']}")
    step(33, "GET", "/api/v1/posts/{post}", 200, as_user="kai_tanaka", cache=cached("MISS"))
    step(34, "GET", "/api/v1/posts/{post}", 200, as_user="kai_tanaka", cache=cached("HIT"))

    # El caché de un usuario: MISS, HIT, y el PUT (write-through) deja la key con lo nuevo.
    # Se usa chloe, que nadie escribió todavía: nora ya entró al caché con el PUT del paso 17.
    ids["other_user"] = subject(tokens["chloe_kim"]["access"])
    step(35, "GET", "/api/v1/users/{other_user}", 200, as_user="ana_garcia",
         cache=cached("MISS"), show=lambda d: f"username={d['username']}")
    step(36, "GET", "/api/v1/users/{other_user}", 200, as_user="ana_garcia", cache=cached("HIT"))
    step(37, "PUT", "/api/v1/users/{other_user}", 200, {"role": "editor"}, as_user="ana_garcia")
    step(38, "GET", "/api/v1/users/{other_user}", 200, as_user="ana_garcia", cache=cached("HIT"),
         show=lambda d: f"role={d['role']}")

    # Comentarios: cualquiera con sesión comenta; solo el autor (o un admin) edita.
    # nora se conecta al WebSocket; kai comenta su post (se guarda el id) y a nora le llega
    with connect(ws_url(tokens["nora_quinn"]["access"])) as nora_ws:
        ws_hello(39, nora_ws, "nora_quinn")
        step(40, "POST", "/api/v1/posts/{post}/comments", 201,
             {"content": "Fixtures changed how I test."}, as_user="kai_tanaka",
             show=lambda d: f"author={d['author']['username']}", save="comment")
        ws_receive(41, nora_ws, "nora_quinn")
    # La notificación también quedó en la base: nora la lista (se guarda el id)
    data = step(42, "GET", "/api/v1/notifications", 200, as_user="nora_quinn",
                show=lambda d: f"total={d['total']} unread={d['unread']}")
    if isinstance(data, dict) and data["items"]:
        ids["notification"] = data["items"][0]["id"]
    # kai no puede marcarla (no es suya: 404); nora sí
    step(43, "PUT", "/api/v1/notifications/{notification}/read", 404, as_user="kai_tanaka")
    step(44, "PUT", "/api/v1/notifications/{notification}/read", 200, as_user="nora_quinn",
         show=lambda d: f"read_at={'sí' if d['read_at'] else 'no'}")
    # Un token adulterado no abre el WebSocket
    ws_rejected(45, forged(tokens["chloe_kim"]["access"]))

    # La imagen del post: solo su autor, solo JPEG o PNG de verdad. Subirla invalida el post.
    png = tiny_png()
    step(46, "POST", "/api/v1/posts/{post}/image", 403, as_user="chloe_kim",
         files={"file": ("cover.png", png, "image/png")})
    step(47, "POST", "/api/v1/posts/{post}/image", 415, as_user="nora_quinn",
         files={"file": ("fake.png", b"not an image", "image/png")})
    step(48, "POST", "/api/v1/posts/{post}/image", 200, as_user="nora_quinn",
         files={"file": ("cover.png", png, "image/png")}, show=lambda d: f"image_url={d['image_url']}")
    # Era HIT en el paso 34; la subida lo borró: MISS otra vez.
    step(49, "GET", "/api/v1/posts/{post}", 200, as_user="kai_tanaka", cache=cached("MISS"))
    # Cualquiera la ve (el post está publicado); y el CSV se descarga en streaming
    step(50, "GET", "/api/v1/posts/{post}/image", 200,
         show=lambda r: f"{r.headers['content-type']} {len(r.content)} bytes")
    step(51, "GET", "/api/v1/posts/export", 200,
         show=lambda r: f"{r.headers['content-type']} {len(r.text.splitlines())} líneas")

    # Comentarios: sin token, 401; solo el autor (o un admin) edita.
    step(52, "POST", "/api/v1/posts/{post}/comments", 401, {"content": "Who am I?"})
    # nora no edita el comentario de kai; kai sí
    step(53, "PUT", "/api/v1/comments/{comment}", 403, {"content": "Edited by the post author."},
         as_user="nora_quinn")
    step(54, "PUT", "/api/v1/comments/{comment}", 200,
         {"content": "Fixtures changed how I write tests."}, as_user="kai_tanaka",
         show=lambda d: f"updated_at>created_at={d['updated_at'] > d['created_at']}")

    # El autosave: 404 sin nada, PUT parcial (sin pisar lo anterior), 422 con campo extra,
    # DELETE y otra vez 404. Es lo único que necesita Redis: sin él, sería un 503.
    if redis_up:
        step(55, "GET", "/api/v1/autosave", 404, as_user="nora_quinn")
        step(56, "PUT", "/api/v1/autosave", 200,
             {"title": "Sin terminar", "content": "Lo que iba escribiendo."}, as_user="nora_quinn",
             show=lambda d: f"title={d['title']} expires_in={d['expires_in']}")
        step(57, "GET", "/api/v1/autosave", 200, as_user="nora_quinn",
             show=lambda d: f"title={d['title']}")
        step(58, "PUT", "/api/v1/autosave", 200, {"content": "Y esto después."},
             as_user="nora_quinn", show=lambda d: f"title={d['title']} content={d['content']}")
        step(59, "PUT", "/api/v1/autosave", 422, {"author": "kai_tanaka"}, as_user="nora_quinn")
        step(60, "DELETE", "/api/v1/autosave", 204, as_user="nora_quinn")
        step(61, "GET", "/api/v1/autosave", 404, as_user="nora_quinn")
    else:
        # Sin Redis no hay dónde guardar: 503 (el campo extra sigue siendo 422).
        print("   (Redis apagado: el autosave responde 503)")
        step(55, "GET", "/api/v1/autosave", 503, as_user="nora_quinn",
             show=lambda d: d["error_code"])
        step(56, "PUT", "/api/v1/autosave", 503, {"title": "Sin terminar"},
             as_user="nora_quinn", show=lambda d: d["error_code"])
        step(57, "GET", "/api/v1/autosave", 503, as_user="nora_quinn",
             show=lambda d: d["error_code"])
        step(58, "PUT", "/api/v1/autosave", 503, {"content": "Y esto después."},
             as_user="nora_quinn", show=lambda d: d["error_code"])
        step(59, "PUT", "/api/v1/autosave", 422, {"author": "kai_tanaka"}, as_user="nora_quinn")
        step(60, "DELETE", "/api/v1/autosave", 503, as_user="nora_quinn",
             show=lambda d: d["error_code"])
        step(61, "GET", "/api/v1/autosave", 503, as_user="nora_quinn",
             show=lambda d: d["error_code"])

    # Refresh con rotación, reuso detectado, logout.
    # El refresh de nora se cambia por un par nuevo
    first_refresh = tokens["nora_quinn"]["refresh"]
    data = step(62, "POST", "/api/v1/auth/refresh", 200, {"refresh_token": first_refresh},
                show=lambda d: "par nuevo")
    # El refresh nuevo, si el paso salió bien
    rotated_refresh = data["refresh_token"] if isinstance(data, dict) else ""
    # Reusar el viejo: 401, y eso revoca también el nuevo
    step(63, "POST", "/api/v1/auth/refresh", 401, {"refresh_token": first_refresh})
    step(64, "POST", "/api/v1/auth/refresh", 401, {"refresh_token": rotated_refresh})
    # Login nuevo, logout, y el refresh revocado ya no sirve
    login(65, "nora_quinn", NORA_PASSWORD)
    step(66, "POST", "/api/v1/auth/logout", 204,
         {"refresh_token": tokens["nora_quinn"]["refresh"]})
    step(67, "POST", "/api/v1/auth/refresh", 401,
         {"refresh_token": tokens["nora_quinn"]["refresh"]})
    # El access token sigue sirviendo después del logout
    step(68, "GET", "/api/v1/auth/me", 200, as_user="nora_quinn",
         show=lambda d: "el access token sigue vigente hasta que vence")

    # Limpieza: todo lo que se creó, en orden, y las reglas que la protegen.
    # nora tiene un post: no se puede borrar (409)
    step(69, "DELETE", "/api/v1/users/{user}", 409, as_user="ana_garcia")
    # El post, la categoría y la usuaria, en ese orden
    step(70, "DELETE", "/api/v1/posts/{post}", 204, as_user="nora_quinn")
    step(71, "DELETE", "/api/v1/categories/{category}", 204, as_user="ana_garcia")
    step(72, "DELETE", "/api/v1/users/{user}", 204, as_user="ana_garcia")

    # Cerrar las sesiones que abrió el recorrido (no son pasos: es limpieza).
    for username in ("ana_garcia", "chloe_kim", "kai_tanaka"):
        # Logout con el refresh de cada login
        httpx.post(BASE_URL + "/api/v1/auth/logout",
                   json={"refresh_token": tokens[username]["refresh"]})

    # El resumen, y código de salida 1 si algún paso falló
    print(f"\n{passed}/{total} pasos con el status esperado")
    sys.exit(0 if passed == total else 1)


# Solo corre main() si el archivo se ejecuta como script
if __name__ == "__main__":
    main()
