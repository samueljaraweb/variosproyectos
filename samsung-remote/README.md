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
