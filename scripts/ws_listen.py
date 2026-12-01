"""Escucha las notificaciones de un usuario por WebSocket y las imprime apenas llegan.

Inicia sesión con la contraseña de desarrollo, abre el WebSocket con el access token y
se queda esperando. Ctrl+C para salir, o --count N para salir después de N notificaciones.

Uso, desde pulse-api/:   uv run python -m scripts.ws_listen ben_carter
"""

# argparse lee los argumentos; json, los mensajes; sys, el código de salida
import argparse
import json
import sys
# La hora de cada mensaje, con milisegundos
from datetime import datetime

# httpx para el login; el cliente de WebSocket síncrono de la librería websockets
import httpx
from websockets.exceptions import ConnectionClosedError, InvalidStatus
from websockets.sync.client import connect

# La contraseña de desarrollo del seed (ver README)
DEV_PASSWORD = "pulse-dev-2026"


def now() -> str:
    # 14:03:07.512: la hora con milisegundos, para ver cuándo llega cada cosa
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


def main() -> None:
    # Los argumentos: quién escucha, y opciones para la URL, la contraseña y el token
    parser = argparse.ArgumentParser(description="Escucha las notificaciones por WebSocket")
    parser.add_argument("username")
    parser.add_argument("--password", default=DEV_PASSWORD)
    parser.add_argument("--url", default="http://localhost:8000")
    # --token: usa ese token tal cual (sin login), para probar uno inválido
    parser.add_argument("--token")
    parser.add_argument("--count", type=int, default=0, help="sale tras N notificaciones")
    args = parser.parse_args()

    # Sin --token: login de OAuth2 (form data) para conseguir el access token
    token = args.token
    if token is None:
        response = httpx.post(f"{args.url}/api/v1/auth/token",
                              data={"username": args.username, "password": args.password})
        # Un login que falla termina aquí, con el status
        if response.status_code != 200:
            sys.exit(f"Login falló: {response.status_code} {response.text}")
        token = response.json()["access_token"]

    # http:// se vuelve ws:// (y https:// se vuelve wss://); el token va en la query
    ws_url = args.url.replace("http", "ws", 1) + f"/api/v1/ws/notifications?token={token}"
    received = 0
    try:
        # connect hace el handshake; el with cierra la conexión al salir
        with connect(ws_url) as websocket:
            # Cada mensaje que manda el servidor, en el momento en que llega
            for raw in websocket:
                message = json.loads(raw)
                print(now(), json.dumps(message, ensure_ascii=False), flush=True)
                # Cuenta solo las notificaciones; con --count, sale al llegar a N
                if message["type"] == "notification":
                    received += 1
                    if args.count and received >= args.count:
                        break
    # El servidor rechazó el handshake (token inválido): llega como un status HTTP
    except InvalidStatus as exc:
        sys.exit(f"{now()} El servidor rechazó la conexión: HTTP {exc.response.status_code}")
    # El servidor cerró con un código de error (1012: se está reiniciando)
    except ConnectionClosedError as exc:
        print(now(), f"El servidor cerró la conexión: código {exc.rcvd.code if exc.rcvd else '?'}")
    # Ctrl+C: salir sin traceback
    except KeyboardInterrupt:
        pass


# Solo corre main() si el archivo se ejecuta como script
if __name__ == "__main__":
    main()
