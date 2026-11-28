# Control remoto para TV Samsung

Controla una Smart TV Samsung (Tizen, modelos 2016 en adelante) desde la PC o desde el celular, por la red local.

## Requisitos
- Python 3.9+ en una PC o Raspberry Pi **conectada a la misma red** que la TV.
- `pip install -r requirements.txt`

## Primeros pasos
```bash
python remote.py discover            # busca la TV y muestra su IP
python remote.py setup 192.168.1.50  # empareja: acepta el aviso "Permitir" en la TV
python remote.py serve               # control web en http://<IP-de-tu-PC>:8080
```
Abre esa dirección en el navegador del celular. Puedes "Agregar a pantalla de inicio" para usarlo como app.

## Línea de comandos
```bash
python remote.py key VOLUP VOLUP MUTE   # varias teclas seguidas
python remote.py app netflix            # netflix, youtube, prime, disney, spotify, max o un ID
python remote.py text "the office"      # escribe en el buscador abierto en la TV
python remote.py power                  # enciende (Wake-on-LAN) o apaga
python remote.py info                   # modelo, MAC, estado
```

## Qué se puede hacer SIN emparejar (sin control físico)

¿Perdiste el control y no puedes aceptar el aviso de la TV? Primero averigua qué permite tu modelo:
```bash
python remote.py probe --host 192.168.0.100
```
Te dice qué canales responden sin permiso. Según el modelo, puedes tener:
- **Abrir apps** (casi siempre): comando `openapp`.
- **Volumen** por UPnP/DLNA (en varios modelos): comando `vol`.

### Volumen sin emparejar (UPnP/DLNA)
```bash
python remote.py vol up   --host 192.168.0.100     # sube
python remote.py vol down --host 192.168.0.100     # baja
python remote.py vol 15   --host 192.168.0.100     # pone el volumen en 15
python remote.py vol mute --host 192.168.0.100     # silencia
python remote.py vol get  --host 192.168.0.100     # consulta el volumen
```
Esto usa un canal distinto (RenderingControl UPnP) que no pide permiso. **No todos los modelos lo exponen**; `probe` te lo confirma. Las flechas, OK, encender y los menús siguen necesitando emparejar.

## Abrir apps sin emparejar (sin aceptar nada en la TV)

Muchas TVs permiten **abrir apps por HTTP sin pedir permiso**. Útil si perdiste el control y no puedes aceptar el aviso de emparejamiento:
```bash
python remote.py openapp youtube --host 192.168.0.100   # netflix, prime, disney, spotify...
python remote.py openapp 3201907018807 --host 192.168.0.100   # o un ID de app
```
Esto NO manda teclas (flechas, volumen, OK); solo abre la app. Dentro de algunas apps puedes navegar con lo que ofrezca la propia app.

## Encender la TV
Apagar funciona siempre. Para **encender** se usa Wake-on-LAN, que necesita:
- La MAC de la TV (se guarda sola en `setup` si la TV estaba encendida, o usa `--mac`).
- En la TV: *Configuración → General → Red → Configuración experta → Encender con dispositivo móvil* (o "IP Remote") activado.
- Funciona mejor si la TV está conectada por cable.

## Problemas comunes
- **No conecta / la TV rechaza:** revisa *Configuración → General → Administrador de dispositivos externos → Administrador de conexión de dispositivos* y permite el acceso o borra "Control Python" de la lista de bloqueados.
- **Modelos 2016–2017:** prueba `python remote.py setup <IP> --port 8001`.
- **TVs anteriores a 2016** (Orsay) usan otro protocolo y no son compatibles.

## Seguridad
El token de emparejamiento queda en `config.json` (excluido de git). El servidor web no tiene contraseña: cualquiera en tu red Wi-Fi puede usarlo.
