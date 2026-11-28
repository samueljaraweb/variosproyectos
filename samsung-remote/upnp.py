"""Control de volumen por UPnP/DLNA (RenderingControl).

Este canal es distinto del control remoto por WebSocket: muchas TVs Samsung
exponen un "MediaRenderer" UPnP que permite subir/bajar/silenciar el volumen
SIN pedir permiso ni emparejar. No está disponible en todos los modelos.

Flujo:
  1. Descubrir el MediaRenderer por SSDP (o usar una URL de descripción dada).
  2. Leer el XML de descripción y encontrar el servicio RenderingControl
     y su controlURL.
  3. Enviar acciones SOAP: GetVolume, SetVolume, SetMute.
"""

from __future__ import annotations

import socket
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

RC = "urn:schemas-upnp-org:service:RenderingControl:1"


class UPnPError(Exception):
    pass


def _ssdp_locations(timeout: float = 3.0) -> list[str]:
    """Busca MediaRenderers por SSDP y devuelve sus URLs de descripción."""
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
           'MAN: "ssdp:discover"\r\nMX: 2\r\n'
           "ST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n").encode()
    locs: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as s:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.settimeout(timeout)
        s.sendto(msg, ("239.255.255.250", 1900))
        try:
            while True:
                data, _ = s.recvfrom(4096)
                for line in data.decode(errors="ignore").splitlines():
                    if line.lower().startswith("location:"):
                        loc = line.split(":", 1)[1].strip()
                        if loc not in locs:
                            locs.append(loc)
        except socket.timeout:
            pass
    return locs


def _candidate_locations(host: str) -> list[str]:
    """URLs de descripción habituales en TVs Samsung, por si SSDP no responde."""
    paths = [
        ":9197/dmr", ":7676/smp_2_", ":7676/smp_3_", ":7676/smp_4_",
        ":9197/dmr/SamsungMRDesc.xml", ":8001/api/v2/",
    ]
    return [f"http://{host}{p}" for p in paths]


def _strip_ns(tag: str) -> str:
    return tag.split("}")[-1]


def find_rendering_control(location: str, timeout: float = 4.0) -> str:
    """Devuelve la controlURL absoluta del servicio RenderingControl, o lanza error."""
    try:
        with urllib.request.urlopen(location, timeout=timeout) as r:
            xml = r.read()
    except OSError as e:
        raise UPnPError(f"No se pudo leer la descripción en {location} ({e})") from e
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise UPnPError(f"La descripción no es XML válido: {e}") from e

    for svc in root.iter():
        if _strip_ns(svc.tag) != "service":
            continue
        kids = {_strip_ns(c.tag): (c.text or "") for c in svc}
        if kids.get("serviceType", "").startswith("urn:schemas-upnp-org:service:RenderingControl"):
            ctrl = kids.get("controlURL", "")
            if ctrl:
                return urllib.parse.urljoin(location, ctrl)
    raise UPnPError("La TV respondió, pero no expone RenderingControl (no hay control UPnP de volumen).")


def discover_control_url(host: str, timeout: float = 3.0) -> str:
    """Encuentra la controlURL de RenderingControl para una TV."""
    errors = []
    for loc in _ssdp_locations(timeout) + _candidate_locations(host):
        # Nos quedamos solo con descripciones del host pedido.
        if host not in loc:
            continue
        try:
            return find_rendering_control(loc)
        except UPnPError as e:
            errors.append(str(e))
    raise UPnPError("No se encontró control de volumen UPnP en la TV. "
                    "Este modelo probablemente no lo permite. Detalle: "
                    + " | ".join(errors[-2:]))


def _soap(control_url: str, action: str, args: dict, timeout: float = 4.0) -> str:
    body_args = "".join(f"<{k}>{v}</{k}>" for k, v in args.items())
    body = (
        '<?xml version="1.0"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
        f'<u:{action} xmlns:u="{RC}">{body_args}</u:{action}>'
        '</s:Body></s:Envelope>'
    ).encode()
    req = urllib.request.Request(control_url, data=body, method="POST", headers={
        "Content-Type": 'text/xml; charset="utf-8"',
        "SOAPACTION": f'"{RC}#{action}"',
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode(errors="ignore")
    except urllib.error.HTTPError as e:
        raise UPnPError(f"La TV rechazó la acción {action} (código {e.code}).") from e
    except OSError as e:
        raise UPnPError(f"No se pudo enviar la acción {action} ({e}).") from e


def get_volume(control_url: str) -> int:
    xml = _soap(control_url, "GetVolume", {"InstanceID": 0, "Channel": "Master"})
    root = ET.fromstring(xml)
    for el in root.iter():
        if _strip_ns(el.tag) == "CurrentVolume":
            return int(el.text or 0)
    raise UPnPError("La TV no devolvió el volumen.")


def set_volume(control_url: str, level: int) -> None:
    level = max(0, min(100, int(level)))
    _soap(control_url, "SetVolume",
          {"InstanceID": 0, "Channel": "Master", "DesiredVolume": level})


def set_mute(control_url: str, mute: bool) -> None:
    _soap(control_url, "SetMute",
          {"InstanceID": 0, "Channel": "Master", "DesiredMute": 1 if mute else 0})
