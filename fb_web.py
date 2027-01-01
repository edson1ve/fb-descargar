#!/usr/bin/env python3
"""Interfaz web local de fb-descargar: sin consola.

Pega una URL de Facebook, pulsa Descargar y la herramienta gestiona sola
la cola: video, audio, miniatura, subtítulos, transcripción, fotogramas,
metadatos y manifest. Biblioteca automática de lo ya descargado.

Escucha en el WSL (0.0.0.0:8791); Windows lo publica SOLO en la IP
Tailscale del equipo mediante portproxy, con firewall limitado a la
tailnet (100.64.0.0/10). No queda expuesto a internet ni a la LAN.
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

BASE = Path.home() / "descargas-facebook"
BASE.mkdir(parents=True, exist_ok=True)
TOOL = Path.home() / "facebook-descargador" / "fb_descargar.py"
PORT = int(os.environ.get("FB_DESCARGAR_PORT", "8791"))
INBOX = BASE / "urls-pendientes.txt"

JOBS_FILE = BASE / "trabajos.json"
jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()


def save_jobs() -> None:
    try:
        with jobs_lock:
            data = sorted(jobs.values(), key=lambda j: j["creado"],
                          reverse=True)[:50]
        JOBS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def load_jobs() -> None:
    try:
        if JOBS_FILE.exists():
            for job in json.loads(JOBS_FILE.read_text(encoding="utf-8")):
                if job.get("estado") in ("en cola", "descargando",
                                         "procesando"):
                    job["estado"] = "interrumpido"
                    job["mensaje"] = "Interrumpido por reinicio del servicio"
                jobs[job["id"]] = job
    except Exception:  # noqa: BLE001
        pass
queue: list[str] = []
queue_cond = threading.Condition()


def new_job(url: str, opciones: dict) -> dict:
    job = {
        "id": uuid.uuid4().hex[:8],
        "url": url,
        "opciones": opciones,
        "estado": "en cola",
        "fase": "en cola",
        "progreso": 0,
        "velocidad": None,
        "eta": None,
        "tamano": None,
        "mensaje": "En cola…",
        "titulo": None,
        "carpeta": None,
        "destino": str(BASE),
        "creado": time.strftime("%Y-%m-%d %H:%M:%S"),
        "iniciado": None,
        "finalizado": None,
        "log": [],
    }
    with jobs_lock:
        jobs[job["id"]] = job
    save_jobs()
    with queue_cond:
        queue.append(job["id"])
        queue_cond.notify()
    return job


def run_job(job: dict) -> None:
    op = job["opciones"]
    cmd = ["python3", str(TOOL)]
    if op.get("calidad"):
        cmd += ["--calidad", str(op["calidad"])]
    if op.get("fotogramas"):
        cmd += ["--fotogramas", str(op["fotogramas"])]
    if op.get("cookies"):
        cmd += ["--cookies-from-browser", str(op["cookies"])]
    if op.get("sin_video"):
        cmd += ["--sin-video"]
    cmd.append(job["url"])
    job["estado"] = "descargando"
    job["fase"] = "leyendo enlace"
    job["mensaje"] = "Leyendo el enlace en Facebook…"
    job["iniciado"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_jobs()
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                bufsize=1)
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            job["log"] = (job["log"] + [line])[-80:]
            m = re.search(
                r"\[download\]\s+(\d+(?:\.\d+)?)%\s+of\s+~?\s*([\d.]+\s*\w+)"
                r"(?:\s+at\s+([\d.]+\s*\w+/s|Unknown B/s))?"
                r"(?:\s+ETA\s+([\d:]+|Unknown))?", line)
            if m:
                job["fase"] = "descargando"
                job["progreso"] = float(m.group(1))
                job["tamano"] = m.group(2).strip()
                job["velocidad"] = (m.group(3) or "").strip() or None
                job["eta"] = (m.group(4) or "").strip() or None
                job["mensaje"] = f"Descargando… {job['progreso']:.1f}%"
            elif line.startswith("Título:"):
                job["titulo"] = line.split(":", 1)[1].strip()
            elif line.startswith("Destino:"):
                job["destino"] = line.split(":", 1)[1].strip()
                job["carpeta"] = job["destino"]
            elif line.startswith("Fase:"):
                fase = line.split(":", 1)[1].strip()
                job["fase"] = fase
                if fase != "descargando":
                    job["estado"] = "procesando"
                    job["velocidad"] = None
                    job["eta"] = None
                job["mensaje"] = {
                    "descargando": "Descargando video y audio…",
                    "extrayendo audio": "Extrayendo audio MP3…",
                    "transcribiendo": "Generando transcripción…",
                    "fotogramas": "Extrayendo fotogramas…",
                }.get(fase, fase)
            elif line.startswith("Listo en:"):
                job["carpeta"] = line.split(":", 1)[1].strip()
                job["destino"] = job["carpeta"]
            elif line.startswith("Transcripción:"):
                job["mensaje"] = "Transcripción lista"
            elif "[Merger]" in line:
                job["fase"] = "uniendo video y audio"
                job["mensaje"] = "Uniendo video y audio…"
            if job["progreso"] in (0, 100) or int(job["progreso"]) % 5 == 0:
                save_jobs()
        rc = proc.wait()
        job["finalizado"] = time.strftime("%Y-%m-%d %H:%M:%S")
        job["velocidad"] = None
        job["eta"] = None
        if rc == 0:
            job["estado"] = "completado"
            job["fase"] = "finalizado"
            job["progreso"] = 100
            job["mensaje"] = "Finalizado correctamente"
        else:
            job["estado"] = "error"
            job["fase"] = "error"
            job["mensaje"] = f"Terminó con error (código {rc}). Revisa el registro."
    except Exception as exc:  # noqa: BLE001
        job["estado"] = "error"
        job["fase"] = "error"
        job["finalizado"] = time.strftime("%Y-%m-%d %H:%M:%S")
        job["mensaje"] = f"Error: {exc}"
    save_jobs()


def worker() -> None:
    while True:
        with queue_cond:
            while not queue:
                queue_cond.wait()
            job_id = queue.pop(0)
        with jobs_lock:
            job = jobs.get(job_id)
        if job:
            run_job(job)


def inbox_watcher() -> None:
    """Gestión automática: URLs pegadas en urls-pendientes.txt entran solas."""
    seen: set[str] = set()
    while True:
        try:
            if INBOX.exists():
                for raw in INBOX.read_text(encoding="utf-8").splitlines():
                    url = raw.strip()
                    if url.startswith("http") and url not in seen:
                        seen.add(url)
                        new_job(url, {})
        except Exception:  # noqa: BLE001
            pass
        time.sleep(5)


def estado_servicio() -> dict:
    def version(cmd: list[str]) -> str | None:
        try:
            out = subprocess.run(cmd, capture_output=True, text=True,
                                 timeout=10)
            return (out.stdout or out.stderr).strip().splitlines()[0]
        except Exception:  # noqa: BLE001
            return None

    disco = shutil.disk_usage(BASE)
    with jobs_lock:
        activos = sum(1 for j in jobs.values()
                      if j["estado"] in ("en cola", "descargando",
                                         "procesando"))
        total = len(jobs)
    return {
        "ok": True,
        "servicio": "en línea",
        "equipo": socket.gethostname(),
        "puerto": PORT,
        "carpeta_destino": str(BASE),
        "disco_libre_gb": round(disco.free / 1e9, 1),
        "yt_dlp": version(["yt-dlp", "--version"]),
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "trabajos_activos": activos,
        "trabajos_registrados": total,
        "hora": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def biblioteca() -> list[dict]:
    items = []
    if not BASE.exists():
        return items
    for folder in sorted(BASE.iterdir(), key=lambda p: p.stat().st_mtime,
                         reverse=True):
        if not folder.is_dir():
            continue
        manifest_path = folder / "manifest.json"
        data = {}
        if manifest_path.exists():
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                data = {}
        archivos = []
        for path in sorted(folder.iterdir()):
            if path.is_file():
                archivos.append({
                    "nombre": path.name,
                    "bytes": path.stat().st_size,
                    "url": "/archivo/" + quote(folder.name) + "/" + quote(path.name),
                })
        items.append({
            "carpeta": folder.name,
            "ruta_wsl": str(folder),
            "titulo": data.get("titulo") or folder.name,
            "autor": data.get("autor"),
            "duracion": data.get("duracion_segundos"),
            "fuente": data.get("url_canonica") or data.get("url_solicitada"),
            "transcripcion": data.get("transcripcion"),
            "fuente_transcripcion": data.get("fuente_transcripcion"),
            "archivos": archivos,
        })
    return items


HTML = r"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Descargador de Facebook</title>
<style>
:root{--bg:#0f1420;--card:#1a2233;--txt:#eef2f8;--mut:#9fb0c7;--acc:#3b82f6;--ok:#22c55e;--err:#ef4444}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--txt)}
.wrap{max-width:980px;margin:0 auto;padding:28px 18px 60px}
h1{font-size:28px;margin:0 0 6px}.sub{color:var(--mut);margin:0 0 22px}
.card{background:var(--card);border:1px solid #2a3752;border-radius:14px;padding:20px;margin-bottom:18px}
label{display:block;font-size:13px;color:var(--mut);margin:12px 0 5px}
input[type=text],select{width:100%;padding:12px;border-radius:9px;border:1px solid #33415e;background:#0d1322;color:var(--txt);font-size:15px}
.row{display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px}
@media(max-width:700px){.row{grid-template-columns:1fr}}
button{margin-top:18px;background:var(--acc);color:#fff;border:0;border-radius:10px;padding:13px 26px;font-size:16px;font-weight:600;cursor:pointer}
button:disabled{opacity:.5}
.job{border-top:1px solid #2a3752;padding:12px 0}.job:first-child{border-top:0}
.bar{height:10px;background:#0d1322;border-radius:6px;overflow:hidden;margin:8px 0}
.bar>i{display:block;height:100%;background:var(--acc);width:0;transition:width .4s}
.estado{font-weight:700}.completado{color:var(--ok)}.error{color:var(--err)}
small{color:var(--mut);word-break:break-all}
a{color:#7db3ff;text-decoration:none}a:hover{text-decoration:underline}
.files a{display:inline-block;margin:3px 8px 3px 0;background:#0d1322;border:1px solid #33415e;padding:5px 10px;border-radius:20px;font-size:13px}
h2{font-size:20px;margin:26px 0 12px}.vacio{color:var(--mut)}
details{margin-top:8px}pre{white-space:pre-wrap;font-size:12px;color:var(--mut);max-height:220px;overflow:auto}
.banner{display:flex;flex-wrap:wrap;gap:8px 18px;align-items:center;background:#12241a;border:1px solid #1f4d33;border-radius:12px;padding:12px 16px;margin-bottom:18px;font-size:14px}
.banner.malo{background:#2a1414;border-color:#5b2323}
.dot{width:11px;height:11px;border-radius:50%;background:var(--ok);display:inline-block;box-shadow:0 0 8px var(--ok)}
.banner.malo .dot{background:var(--err);box-shadow:0 0 8px var(--err)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin:10px 0}
.stat{background:#0d1322;border:1px solid #2a3752;border-radius:10px;padding:9px 12px}
.stat b{display:block;font-size:17px}.stat span{font-size:12px;color:var(--mut)}
.pct{font-size:26px;font-weight:800}
.ruta{background:#0d1322;border:1px solid #2a3752;border-radius:9px;padding:9px 12px;word-break:break-all;font-size:13px;margin-top:8px}
</style></head><body><div class="wrap">
<h1>Descargador de Facebook</h1>
<p class="sub">Pega el enlace y pulsa Descargar. Se gestiona solo: video, audio, miniatura,
subtítulos, transcripción, fotogramas y metadatos quedan en tu biblioteca.</p>
<div class="banner" id="banner"><span class="dot"></span><span>Comprobando conectividad…</span></div>

<div class="card">
<label>Enlace de Facebook (video, reel o compartir)</label>
<input id="url" type="text" placeholder="https://www.facebook.com/share/v/…" autofocus>
<div class="row">
<div><label>Calidad</label><select id="calidad">
<option value="best">La mejor disponible</option><option value="1080">1080p</option>
<option value="720">720p</option><option value="480">480p</option></select></div>
<div><label>Fotogramas (tiempos, opcional)</label>
<input id="fotogramas" type="text" placeholder="00:01:31,00:26:18"></div>
<div><label>Sesión (solo si el video la exige)</label><select id="cookies">
<option value="">Sin sesión (público)</option><option value="chrome">Mis cookies de Chrome</option>
<option value="edge">Mis cookies de Edge</option><option value="firefox">Mis cookies de Firefox</option>
</select></div></div>
<button id="btn" onclick="descargar()">Descargar</button>
<span id="aviso" style="margin-left:12px;color:var(--mut)"></span>
</div>

<h2>Trabajos</h2><div class="card" id="jobs"><p class="vacio">Ningún trabajo todavía.</p></div>
<h2>Biblioteca</h2><div id="bib"><p class="vacio">Cargando…</p></div>
</div>
<script>
const $=id=>document.getElementById(id);
async function descargar(){
  const url=$('url').value.trim();
  if(!url){$('aviso').textContent='Pega primero un enlace.';return}
  $('btn').disabled=true;$('aviso').textContent='Añadiendo a la cola…';
  const r=await fetch('/api/descargar',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({url,calidad:$('calidad').value,fotogramas:$('fotogramas').value,cookies:$('cookies').value})});
  const d=await r.json();
  $('aviso').textContent=r.ok?('En cola: trabajo '+d.id):('Error: '+(d.error||r.status));
  if(r.ok)$('url').value='';
  $('btn').disabled=false;refrescar();
}
$('url').addEventListener('keydown',e=>{if(e.key==='Enter')descargar()});
function mb(b){return b>1048576?(b/1048576).toFixed(1)+' MB':Math.round(b/1024)+' KB'}
async function refrescar(){
  try{
    const e=await(await fetch('/api/estado')).json();
    $('banner').className='banner';
    $('banner').innerHTML=`<span class="dot"></span><strong>Conectado</strong>
      <span>Equipo: ${e.equipo} · puerto ${e.puerto}</span>
      <span>Trabajos activos: ${e.trabajos_activos}</span>
      <span>Disco libre: ${e.disco_libre_gb} GB</span>
      <span>yt-dlp ${e.yt_dlp||'?'} · ffmpeg ${e.ffmpeg?'sí':'no'}</span>
      <span>Actualizado: ${e.hora}</span>`;
  }catch(_){
    $('banner').className='banner malo';
    $('banner').innerHTML='<span class="dot"></span><strong>Sin conexión con el servicio</strong><span>Revisa que PC1 y el WSL estén encendidos.</span>';
  }
  const jobs=await(await fetch('/api/trabajos')).json();
  $('jobs').innerHTML=jobs.length?jobs.map(j=>`
    <div class="job">
    <div style="display:flex;justify-content:space-between;align-items:baseline;gap:12px">
      <span class="estado ${j.estado}">${(j.estado||'').toUpperCase()}</span>
      <span class="pct">${Math.round(j.progreso||0)}%</span></div>
    <div>${j.titulo?('<strong>'+j.titulo+'</strong><br>'):''}${j.mensaje||''}</div>
    <div class="bar"><i style="width:${j.progreso||0}%"></i></div>
    <div class="stats">
      <div class="stat"><span>Estado / fase</span><b>${j.fase||j.estado}</b></div>
      <div class="stat"><span>Velocidad</span><b>${j.velocidad||'—'}</b></div>
      <div class="stat"><span>Tiempo restante</span><b>${j.eta||'—'}</b></div>
      <div class="stat"><span>Tamaño</span><b>${j.tamano||'—'}</b></div>
      <div class="stat"><span>Iniciado</span><b style="font-size:13px">${j.iniciado||j.creado||'—'}</b></div>
      <div class="stat"><span>Finalizado</span><b style="font-size:13px">${j.finalizado||'en curso'}</b></div>
    </div>
    <small>Enlace: ${j.url}</small>
    <div class="ruta"><strong>Ruta destino:</strong><br>${j.destino||j.carpeta||'—'}</div>
    <details><summary><small>Registro</small></summary><pre>${(j.log||[]).join('\n')}</pre></details></div>`).join('')
    :'<p class="vacio">Ningún trabajo todavía. Pega un enlace arriba para empezar.</p>';
  const bib=await(await fetch('/api/biblioteca')).json();
  $('bib').innerHTML=bib.length?bib.map(b=>`
    <div class="card"><strong>${b.titulo}</strong><br>
    <small>${b.autor||''}${b.duracion?' · '+Math.round(b.duracion/60)+' min':''}
    ${b.fuente_transcripcion?' · transcripción: '+b.fuente_transcripcion:''}</small>
    ${b.fuente?`<br><small>Fuente: <a href="${b.fuente}" target="_blank">${b.fuente}</a></small>`:''}
    <div class="files" style="margin-top:10px">${b.archivos.map(a=>
      `<a href="${a.url}" target="_blank">${a.nombre} (${mb(a.bytes)})</a>`).join('')}</div>
    <small>En el WSL: ${b.ruta_wsl}</small></div>`).join('')
    :'<p class="vacio">Todavía no hay descargas.</p>';
}
refrescar();setInterval(refrescar,1000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):  # silencio
        pass

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if path == "/":
            body = HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/trabajos":
            with jobs_lock:
                data = sorted(jobs.values(), key=lambda j: j["creado"],
                              reverse=True)
            self.send_json(data)
        elif path == "/api/biblioteca":
            self.send_json(biblioteca())
        elif path in ("/api/salud", "/api/estado"):
            self.send_json(estado_servicio())
        elif path.startswith("/archivo/"):
            rel = path[len("/archivo/"):]
            target = (BASE / rel).resolve()
            if BASE.resolve() not in target.parents or not target.is_file():
                self.send_json({"error": "no encontrado"}, 404)
                return
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.suffix in (".txt", ".json", ".vtt", ".md"):
                ctype += "; charset=utf-8"
            size = target.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with target.open("rb") as fh:
                while chunk := fh.read(1024 * 256):
                    self.wfile.write(chunk)
        else:
            self.send_json({"error": "ruta no encontrada"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/descargar":
            self.send_json({"error": "ruta no encontrada"}, 404)
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception:  # noqa: BLE001
            data = {}
        url = str(data.get("url") or "").strip()
        if not url.startswith("http"):
            self.send_json({"error": "pega un enlace válido"}, 400)
            return
        job = new_job(url, {
            "calidad": data.get("calidad") or "best",
            "fotogramas": data.get("fotogramas") or "",
            "cookies": data.get("cookies") or "",
            "sin_video": bool(data.get("sin_video")),
        })
        self.send_json({"id": job["id"], "estado": job["estado"]})


def main() -> int:
    load_jobs()
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=inbox_watcher, daemon=True).start()
    host = os.environ.get("FB_DESCARGAR_HOST", "0.0.0.0")
    server = ThreadingHTTPServer((host, PORT), Handler)
    print(f"fb-descargar web en http://{host}:{PORT}  (biblioteca: {BASE})",
          flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
