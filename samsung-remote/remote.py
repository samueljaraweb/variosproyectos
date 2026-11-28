#!/usr/bin/env python3
"""Control remoto para TV Samsung: línea de comandos + control web para el celular.

Uso rápido:
  python remote.py discover                 # busca TVs en la red
  python remote.py setup 192.168.1.50       # empareja (acepta el aviso en la TV)
  python remote.py key KEY_VOLUP            # envía una tecla
  python remote.py app netflix              # abre una app
  python remote.py power                    # enciende (WoL) o apaga
  python remote.py serve                    # control web en http://<tu-pc>:8080
"""

from __future__ import annotations

import argparse
import atexit
import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from samsung_tv import APPS, SamsungTV, TVError, discover, is_on, wake_on_lan

BASE = Path(__file__).resolve().parent
CONFIG = BASE / "config.json"
KEY_RE = re.compile(r"^KEY_[A-Z0-9_]+$")


# ---------- configuración ----------
def load_config() -> dict:
    if CONFIG.exists():
        return json.loads(CONFIG.read_text())
    return {}


def save_config(cfg: dict) -> None:
    CONFIG.write_text(json.dumps(cfg, indent=2))


def make_tv(cfg: dict) -> SamsungTV:
    if not cfg.get("host"):
        sys.exit("No hay TV configurada. Ejecuta primero: python remote.py setup <IP-de-la-TV>")

    def store_token(token):
        cfg["token"] = token
        save_config(cfg)

    tv = SamsungTV(cfg["host"], name=cfg.get("name", "Control Python"), token=cfg.get("token"),
                   port=cfg.get("port", 8002), on_token=store_token)
    atexit.register(tv.close)  # cierra la conexión limpiamente al salir
    return tv


def power(tv: SamsungTV, cfg: dict) -> str:
    if is_on(tv.host):
        tv.send_key("KEY_POWER")
        return "apagando"
    if not cfg.get("mac"):
        raise TVError("La TV parece apagada y no hay MAC guardada para Wake-on-LAN.")
    wake_on_lan(cfg["mac"], cfg.get("broadcast", "255.255.255.255"))
    return "encendiendo"


# ---------- servidor web ----------
class Handler(BaseHTTPRequestHandler):
    tv: SamsungTV
    cfg: dict

    def log_message(self, fmt, *args):
        pass  # silencioso

    def _json(self, code: int, data: dict) -> None:
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = (BASE / "static" / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/status":
            self._json(200, {"on": is_on(self.tv.host), "connected": self.tv.connected,
                             "host": self.tv.host, "apps": list(APPS)})
        else:
            self._json(404, {"error": "no encontrado"})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"error": "JSON inválido"})
        try:
            if self.path == "/api/key":
                key = str(data.get("key", ""))
                if not KEY_RE.match(key):
                    return self._json(400, {"error": "tecla inválida"})
                self.tv.send_key(key, data.get("cmd", "Click"))
                return self._json(200, {"ok": True})
            if self.path == "/api/app":
                self.tv.launch_app(str(data.get("app", "")))
                return self._json(200, {"ok": True})
            if self.path == "/api/text":
                self.tv.send_text(str(data.get("text", "")))
                return self._json(200, {"ok": True})
            if self.path == "/api/power":
                return self._json(200, {"ok": True, "state": power(self.tv, self.cfg)})
            return self._json(404, {"error": "no encontrado"})
        except TVError as e:
            return self._json(502, {"error": str(e)})


def serve(cfg: dict, host: str, port: int) -> None:
    Handler.tv = make_tv(cfg)
    Handler.cfg = cfg
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"Control remoto listo en http://{host if host != '0.0.0.0' else '<IP-de-esta-PC>'}:{port}")
    print("Ábrelo desde el navegador del celular (misma red Wi-Fi). Ctrl+C para salir.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# ---------- CLI ----------
def main() -> None:
    p = argparse.ArgumentParser(description="Control remoto para TV Samsung")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("discover", help="buscar TVs Samsung en la red")

    s = sub.add_parser("setup", help="configurar y emparejar la TV")
    s.add_argument("host", help="IP de la TV")
    s.add_argument("--mac", help="MAC de la TV (se detecta sola si la TV está encendida)")
    s.add_argument("--port", type=int, default=8002, help="8002 (por defecto) u 8001 en modelos viejos")

    k = sub.add_parser("key", help="enviar una o varias teclas, ej. KEY_VOLUP")
    k.add_argument("keys", nargs="+")
    k.add_argument("--delay", type=float, default=0.3, help="pausa entre teclas (s)")

    a = sub.add_parser("app", help=f"abrir una app ({', '.join(APPS)} o un ID)")
    a.add_argument("app")

    oa = sub.add_parser("openapp", help="abrir una app por HTTP (NO necesita emparejar ni permiso)")
    oa.add_argument("app")
    oa.add_argument("--host", help="IP de la TV (si no, usa la de config.json)")

    vo = sub.add_parser("vol", help="volumen por UPnP/DLNA (NO necesita emparejar; no todos los modelos)")
    vo.add_argument("accion", help="up, down, mute, unmute, un numero 0-100, o 'get'")
    vo.add_argument("--host", help="IP de la TV (si no, usa la de config.json)")
    vo.add_argument("--step", type=int, default=2, help="cuanto sube/baja con up/down")

    pr = sub.add_parser("probe", help="detectar que se puede hacer sin emparejar")
    pr.add_argument("--host", help="IP de la TV (si no, usa la de config.json)")

    t = sub.add_parser("text", help="escribir texto en un campo de la TV")
    t.add_argument("text")

    sub.add_parser("power", help="encender (Wake-on-LAN) o apagar")
    sub.add_parser("info", help="mostrar información de la TV")

    v = sub.add_parser("serve", help="iniciar el control remoto web")
    v.add_argument("--host", default="0.0.0.0")
    v.add_argument("--port", type=int, default=8080)

    args = p.parse_args()
    cfg = load_config()

    try:
        if args.cmd == "discover":
            tvs = discover()
            if not tvs:
                print("No se encontraron TVs. ¿Está encendida y en la misma red?")
            for tv in tvs:
                print(f"{tv['host']:15}  {tv.get('name') or '?'}  {tv.get('model') or ''}  MAC {tv.get('mac') or '?'}")

        elif args.cmd == "setup":
            cfg.update(host=args.host, port=args.port)
            cfg.pop("token", None)
            if args.mac:
                cfg["mac"] = args.mac
            tv = make_tv(cfg)
            try:
                dev = tv.device_info().get("device", {})
                print(f"TV encontrada: {dev.get('name')} ({dev.get('modelName')})")
                if dev.get("wifiMac") and not args.mac:
                    cfg["mac"] = dev["wifiMac"]
            except Exception:
                print("Aviso: no se pudo leer la información de la TV (¿está encendida?).")
            save_config(cfg)
            print("Conectando... acepta el aviso que aparece en la pantalla de la TV.")
            tv.connect()
            save_config(cfg)
            print("¡Listo! Emparejado." + (f" MAC guardada: {cfg['mac']}" if cfg.get("mac") else ""))

        elif args.cmd == "key":
            tv = make_tv(cfg)
            for i, key in enumerate(args.keys):
                key = key.upper() if key.upper().startswith("KEY_") else "KEY_" + key.upper()
                tv.send_key(key)
                if i < len(args.keys) - 1:
                    time.sleep(args.delay)

        elif args.cmd == "app":
            make_tv(cfg).launch_app(args.app)
        elif args.cmd == "openapp":
            host = args.host or cfg.get("host")
            if not host:
                sys.exit("Falta la IP de la TV. Usa: python remote.py openapp <app> --host <IP>")
            SamsungTV(host).launch_app_http(args.app)
            print(f"Abriendo {args.app} en la TV...")

        elif args.cmd == "vol":
            import upnp
            host = args.host or cfg.get("host")
            if not host:
                sys.exit("Falta la IP de la TV. Usa: python remote.py vol <accion> --host <IP>")
            try:
                url = cfg.get("rc_url") or upnp.discover_control_url(host)
                if url != cfg.get("rc_url"):
                    cfg["rc_url"] = url
                    cfg.setdefault("host", host)
                    save_config(cfg)
                a = args.accion.lower()
                if a == "get":
                    print(f"Volumen: {upnp.get_volume(url)}")
                elif a == "mute":
                    upnp.set_mute(url, True); print("Silenciado.")
                elif a == "unmute":
                    upnp.set_mute(url, False); print("Sonido activado.")
                elif a in ("up", "down"):
                    cur = upnp.get_volume(url)
                    new = cur + args.step if a == "up" else cur - args.step
                    upnp.set_volume(url, new)
                    print(f"Volumen: {cur} -> {max(0, min(100, new))}")
                elif a.isdigit():
                    upnp.set_volume(url, int(a)); print(f"Volumen: {a}")
                else:
                    sys.exit("Accion no valida. Usa: up, down, mute, unmute, get, o un numero 0-100.")
            except upnp.UPnPError as e:
                sys.exit(f"Error: {e}")

        elif args.cmd == "probe":
            import upnp
            host = args.host or cfg.get("host")
            if not host:
                sys.exit("Falta la IP de la TV. Usa: python remote.py probe --host <IP>")
            print(f"Probando la TV en {host}...\n")
            # 1) Info / encendida
            try:
                dev = SamsungTV(host).device_info().get("device", {})
                print(f"[OK]  La TV responde: {dev.get('name')} ({dev.get('modelName')})")
            except Exception:
                print("[--]  La TV no responde por HTTP (¿apagada o IP equivocada?).")
            # 2) Abrir apps
            try:
                SamsungTV(host).launch_app_http("youtube")
                print("[OK]  Abrir apps SIN permiso: funciona (openapp).")
            except TVError:
                print("[--]  Abrir apps sin permiso: no disponible.")
            # 3) Volumen UPnP
            try:
                url = upnp.discover_control_url(host)
                v = upnp.get_volume(url)
                print(f"[OK]  Volumen SIN permiso (UPnP): funciona. Volumen actual: {v} (comando vol).")
                cfg["rc_url"] = url; cfg.setdefault("host", host); save_config(cfg)
            except upnp.UPnPError:
                print("[--]  Volumen sin permiso (UPnP): tu modelo no lo permite.")
            print("\nLo demas (flechas, OK, encender, menus) necesita emparejar: python remote.py setup " + host)
        elif args.cmd == "text":
            make_tv(cfg).send_text(args.text)
        elif args.cmd == "power":
            print(power(make_tv(cfg), cfg).capitalize() + " la TV...")
        elif args.cmd == "info":
            print(json.dumps(make_tv(cfg).device_info(), indent=2, ensure_ascii=False))
        elif args.cmd == "serve":
            serve(cfg, args.host, args.port)
    except TVError as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
