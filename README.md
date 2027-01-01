# fb-descargar — Descargador de Facebook con interfaz web local

Herramienta gratuita y de uso libre, **generada por Muse** (el agente
personal de Meta), para descargar de una URL de Facebook a la que tienes
acceso legítimo todo lo descargable, gestionándolo desde una interfaz
web local sin usar consola:

- **Video** en MP4 (mejor calidad o la altura que elijas)
- **Audio** en MP3 extraído del video
- **Miniatura**, descripción y metadatos completos en JSON
- **Subtítulos** en todos los idiomas disponibles (VTT)
- **Transcripción** en `transcripcion.txt`: desde los subtítulos si
  existen; si no, con Whisper local (faster-whisper o whisper) si está
  instalado
- **Fotogramas** en los tiempos que indiques
- **Manifest** `manifest.json` con tamaños y SHA-256 de cada archivo

![Interfaz web local de fb-descargar: conectividad, trabajo completado al 100 % con estado, ruta destino y biblioteca](docs/captura-oficial.png)

*Imagen oficial de la interfaz local en funcionamiento.*

## Interfaz web (sin consola)

La interfaz muestra en vivo, refrescando cada segundo:

- Banda de **conectividad**: equipo, trabajos activos, disco libre,
  versiones y hora de actualización
- Por cada descarga: **estado y fase** (en cola → descargando → uniendo
  → extrayendo audio → transcribiendo → finalizado), **porcentaje**,
  barra de progreso, **velocidad**, **tiempo restante**, tamaño, hora de
  inicio, hora de **finalización** y **ruta destino** exacta
- **Biblioteca** automática con todo lo descargado, archivo por archivo
- Historial persistente de trabajos tras reinicios
- Cola automática: las URLs pegadas en
  `~/descargas-facebook/urls-pendientes.txt` entran solas

### Puesta en marcha (Windows + WSL / Linux)

Requisitos: Python 3.10+, [`yt-dlp`](https://github.com/yt-dlp/yt-dlp)
(`pip3 install --user -U yt-dlp`) y `ffmpeg`. Opcional, para transcribir
sin subtítulos: `pip3 install --user faster-whisper`.

```bash
bash instalar.sh        # instala en ~/facebook-descargador y ~/bin/fb-descargar
bash arrancar.sh        # arranca la interfaz web
```

Abre <http://127.0.0.1:8791/>, pega el enlace y pulsa **Descargar**.

En Windows, `Abrir-Descargador-Facebook.bat` arranca el servicio en el
WSL y abre el navegador; `Descargador-Facebook-Autoarranque.bat` en la
carpeta Inicio lo deja disponible al iniciar sesión.

### Acceso desde tu red Tailscale (opcional)

`actualizar-red-tailscale.ps1` (PowerShell como administrador) publica la
interfaz solo en la IP Tailscale de tu equipo, con firewall limitado a la
tailnet (`100.64.0.0/10`): accesible desde tus equipos Tailscale, nunca
desde internet ni desde la LAN. La interfaz no tiene clave propia; su
protección es la tailnet. Si cambia la IP interna del WSL, re-ejecuta el
script.

## Uso por consola (opcional)

```bash
fb-descargar 'https://www.facebook.com/share/v/XXXX/'
fb-descargar --solo-info 'URL'
fb-descargar --fotogramas 00:01:31,00:26:18 'URL'
fb-descargar --calidad 720 'URL'
fb-descargar --cookies-from-browser chrome 'URL'   # contenido que exige tu sesión
```

Salida por defecto: `~/descargas-facebook/<titulo>-<id>/`

## Notas y uso responsable

- No salta controles de acceso: para contenido que exige sesión usa tus
  propias cookies (`--cookies-from-browser` o el selector de la interfaz).
- Respeta los derechos del contenido descargado: uso propio, estudio y
  archivo; para publicar, cita la fuente y a su autor.
- La transcripción automática puede traer errores; el `manifest.json`
  declara su fuente (subtítulos o Whisper local).

## Licencia

MIT — uso libre y público. Ver [LICENSE](LICENSE).

*Herramienta generada por Muse.*

## Sitio web oficial

Este proyecto forma parte del ecosistema de Cripto Inversiones. El sitio
oficial de proyectos es
[proyectos.criptoinversiones.net](https://proyectos.criptoinversiones.net/).
