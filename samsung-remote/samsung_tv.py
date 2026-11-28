"""Cliente para controlar TVs Samsung Smart (Tizen, 2016+) por la red local.

Protocolo:
  - WebSocket seguro en el puerto 8002 (wss, certificado autofirmado) o
    WebSocket plano en el 8001 en modelos más viejos.
  - La primera vez la TV muestra un aviso "¿Permitir?"; al aceptarlo devuelve
    un token que hay que guardar para no tener que volver a autorizar.
  - Encender la TV desde apagada solo es posible con Wake-on-LAN (requiere la
    MAC de la TV y tener activado "Encender con dispositivo móvil" / IP remota).
"""

from __future__ import annotations

import base64
import json
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import websocket  # pip install websocket-client

# Aplicaciones populares (los IDs pueden variar según el modelo/región).
APPS = {
    "netflix": "3201907018807",
    "youtube": "111299001912",
    "prime": "3201910019365",
    "disney": "3201901017640",
    "spotify": "3201606009684",
    "max": "3202301029760",
}


class TVError(Exception):
    pass


class SamsungTV:
    def __init__(self, host: str, name: str = "Control Python", token: str | None = None,
                 port: int = 8002, timeout: float = 5.0, on_token=None):
        self.host = host
        self.name = name
        self.token = token
        self.port = port
        self.timeout = timeout
        self.on_token = on_token  # callback(token) para persistir el token
        self._ws: websocket.WebSocket | None = None
        self._lock = threading.Lock()

    # ---------- conexión ----------
    def _url(self) -> str:
        scheme = "wss" if self.port == 8002 else "ws"
        name = base64.b64encode(self.name.encode()).decode()
        url = (f"{scheme}://{self.host}:{self.port}/api/v2/channels/"
               f"samsung.remote.control?name={urllib.parse.quote(name)}")
        if self.token:
            url += f"&token={self.token}"
        return url

    def connect(self, auth_timeout: float = 30.0) -> None:
        """Abre la conexión. La primera vez espera a que aceptes el aviso en la TV."""
        self.close()
        try:
            ws = websocket.create_connection(
                self._url(), timeout=self.timeout,
                sslopt={"cert_reqs": ssl.CERT_NONE, "check_hostname": False},
            )
        except (OSError, websocket.WebSocketException) as e:
            raise TVError(f"No se pudo conectar con la TV en {self.host}:{self.port} ({e})") from e

        ws.settimeout(auth_timeout)
        try:
            while True:
                msg = json.loads(ws.recv())
                event = msg.get("event")
                if event == "ms.channel.connect":
                    token = (msg.get("data") or {}).get("token")
                    if token and token != self.token:
                        self.token = token
                        if self.on_token:
                            self.on_token(token)
                    break
                if event in ("ms.channel.unauthorized", "ms.channel.timeOut"):
                    raise TVError("La TV rechazó la conexión (no se aceptó el aviso o se agotó el tiempo).")
        except (OSError, websocket.WebSocketException, ValueError) as e:
            ws.close()
            raise TVError(f"Error durante la autorización: {e}") from e
        except TVError:
            ws.close()
            raise

        ws.settimeout(self.timeout)
        self._ws = ws
        # La TV envía eventos que no usamos; los leemos en segundo plano para
        # no llenar el buffer y para detectar cuándo se cierra la conexión.
        threading.Thread(target=self._drain, args=(ws,), daemon=True).start()

    def _drain(self, ws) -> None:
        ws.settimeout(None)
        try:
            while ws.connected:
                ws.recv()
        except Exception:
            pass
        finally:
            if self._ws is ws:
                self._ws = None

    def close(self) -> None:
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None

    @property
    def connected(self) -> bool:
        return bool(self._ws and self._ws.connected)

    def _send(self, payload: dict) -> None:
        data = json.dumps(payload)
        with self._lock:
            for attempt in (1, 2):
                if not self.connected:
                    self.connect()
                try:
                    self._ws.send(data)
                    return
                except (OSError, websocket.WebSocketException):
                    self.close()
                    if attempt == 2:
                        raise TVError("Se perdió la conexión con la TV.")

    # ---------- comandos ----------
    def send_key(self, key: str, cmd: str = "Click") -> None:
        """cmd: 'Click', 'Press' (mantener) o 'Release' (soltar)."""
        self._send({
            "method": "ms.remote.control",
            "params": {"Cmd": cmd, "DataOfCmd": key, "Option": "false",
                       "TypeOfRemote": "SendRemoteKey"},
        })

    def hold_key(self, key: str, seconds: float) -> None:
        self.send_key(key, "Press")
        time.sleep(seconds)
        self.send_key(key, "Release")

    def send_text(self, text: str) -> None:
        """Escribe texto en un campo de búsqueda/teclado abierto en la TV."""
        self._send({
            "method": "ms.remote.control",
            "params": {"Cmd": base64.b64encode(text.encode()).decode(),
                       "DataOfCmd": "base64", "TypeOfRemote": "SendInputString"},
        })

    def launch_app(self, app_id: str) -> None:
        app_id = APPS.get(app_id.lower(), app_id)
        self._send({
            "method": "ms.channel.emit",
            "params": {"event": "ed.apps.launch", "to": "host",
                       "data": {"appId": app_id, "action_type": "DEEP_LINK"}},
        })

    def device_info(self) -> dict:
        """Información del equipo (modelo, nombre, MAC, estado) vía REST."""
        with urllib.request.urlopen(f"http://{self.host}:8001/api/v2/", timeout=self.timeout) as r:
            return json.load(r)

    # ---------- apps vía REST (sin emparejar / sin permiso) ----------
    def launch_app_http(self, app_id: str) -> None:
        """Abre una app por HTTP. No necesita token ni aceptar el aviso en la TV."""
        app_id = APPS.get(app_id.lower(), app_id)
        req = urllib.request.Request(
            f"http://{self.host}:8001/api/v2/applications/{app_id}", method="POST")
        try:
            urllib.request.urlopen(req, timeout=self.timeout).close()
        except urllib.error.HTTPError as e:
            raise TVError(f"La TV no abrió la app (código {e.code}). "
                          f"Puede que no esté instalada o que este modelo sí pida permiso.") from e
        except OSError as e:
            raise TVError(f"No se pudo conectar con la TV ({e}).") from e

    def app_status(self, app_id: str) -> dict:
        """Estado de una app (instalada, abierta…) por HTTP, sin permiso."""
        app_id = APPS.get(app_id.lower(), app_id)
        with urllib.request.urlopen(
                f"http://{self.host}:8001/api/v2/applications/{app_id}", timeout=self.timeout) as r:
            return json.load(r)


def is_on(host: str, timeout: float = 1.5) -> bool:
    """La API REST solo responde con la TV encendida."""
    try:
        with urllib.request.urlopen(f"http://{host}:8001/api/v2/", timeout=timeout) as r:
            info = json.load(r)
        return info.get("device", {}).get("PowerState", "on") == "on"
    except Exception:
        return False


def wake_on_lan(mac: str, broadcast: str = "255.255.255.255") -> None:
    """Envía el 'paquete mágico' para encender la TV."""
    mac_bytes = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(mac_bytes) != 6:
        raise ValueError(f"MAC inválida: {mac}")
    packet = b"\xff" * 6 + mac_bytes * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for port in (9, 7):
            s.sendto(packet, (broadcast, port))


def discover(timeout: float = 3.0) -> list[dict]:
    """Busca TVs Samsung en la red mediante SSDP."""
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
           'MAN: "ssdp:discover"\r\nMX: 2\r\n'
           "ST: urn:samsung.com:device:RemoteControlReceiver:1\r\n\r\n").encode()
    hosts: set[str] = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as s:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.settimeout(timeout)
        s.sendto(msg, ("239.255.255.250", 1900))
        end = time.time() + timeout
        while time.time() < end:
            try:
                _, addr = s.recvfrom(4096)
                hosts.add(addr[0])
            except socket.timeout:
                break
    found = []
    for h in sorted(hosts):
        entry = {"host": h}
        try:
            dev = SamsungTV(h, timeout=2).device_info().get("device", {})
            entry.update(name=dev.get("name"), model=dev.get("modelName"), mac=dev.get("wifiMac"))
        except Exception:
            pass
        found.append(entry)
    return found
