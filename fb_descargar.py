#!/usr/bin/env python3
"""Descargador de contenido de Facebook para uso propio.

Descarga, cuando la fuente lo permite y el usuario tiene acceso legítimo:
video, audio, miniatura, descripción, metadatos (JSON), subtítulos y
fotogramas. Si hay subtítulos, genera transcripción en texto plano.
Si no los hay y está instalado faster-whisper o whisper, transcribe el
audio localmente.

No salta controles de acceso: para contenido que exige sesión, el usuario
puede pasar sus propias cookies con --cookies-from-browser o --cookies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, text=True, check=check)


def slug(text: str, fallback: str = "facebook") -> str:
    text = re.sub(r"[^A-Za-z0-9áéíóúñÁÉÍÓÚÑ _.-]+", "", text or "").strip()
    text = re.sub(r"\s+", "-", text)[:80].strip("-.")
    return text or fallback


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def cookie_args(args: argparse.Namespace) -> list[str]:
    out: list[str] = []
    if args.cookies_from_browser:
        out += ["--cookies-from-browser", args.cookies_from_browser]
    if args.cookies:
        out += ["--cookies", str(args.cookies)]
    return out


def get_info(url: str, args: argparse.Namespace) -> dict:
    cmd = ["yt-dlp", "--dump-single-json", "--no-warnings", *cookie_args(args), url]
    print("+", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(
            "yt-dlp no pudo leer la URL. Si el contenido exige sesión, "
            "reintenta con --cookies-from-browser chrome (o edge/firefox) "
            "desde el equipo donde tienes tu sesión iniciada."
        )
    return json.loads(proc.stdout)


def clean_subtitles_to_text(folder: Path) -> Path | None:
    """Convierte el primer .vtt/.srt encontrado a transcripcion.txt."""
    subs = sorted(folder.glob("*.vtt")) + sorted(folder.glob("*.srt"))
    if not subs:
        return None
    lines: list[str] = []
    seen: set[str] = set()
    for raw in subs[0].read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line == "WEBVTT" or "-->" in line:
            continue
        if re.fullmatch(r"\d+", line) or line.startswith(("NOTE", "Kind:", "Language:")):
            continue
        line = re.sub(r"<[^>]+>", "", line).strip()
        if line and line not in seen:
            seen.add(line)
            lines.append(line)
    if not lines:
        return None
    out = folder / "transcripcion.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def transcribe_with_whisper(folder: Path, audio: Path | None, idioma: str) -> Path | None:
    """Transcribe con faster-whisper o whisper si están instalados."""
    if audio is None or not audio.exists():
        return None
    # faster-whisper (API de Python)
    try:
        from faster_whisper import WhisperModel  # type: ignore

        print("Transcribiendo con faster-whisper (modelo small)…", flush=True)
        model = WhisperModel("small", device="auto", compute_type="auto")
        segments, _info = model.transcribe(str(audio), language=idioma or None)
        text = "\n".join(seg.text.strip() for seg in segments if seg.text.strip())
        if text:
            out = folder / "transcripcion.txt"
            out.write_text(text + "\n", encoding="utf-8")
            return out
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        print(f"faster-whisper falló: {exc}", file=sys.stderr)
    # whisper (CLI de OpenAI)
    if shutil.which("whisper"):
        print("Transcribiendo con whisper…", flush=True)
        cmd = ["whisper", str(audio), "--model", "small", "--output_format", "txt",
               "--output_dir", str(folder)]
        if idioma:
            cmd += ["--language", idioma]
        proc = run(cmd, check=False)
        candidate = folder / (audio.stem + ".txt")
        if proc.returncode == 0 and candidate.exists():
            out = folder / "transcripcion.txt"
            candidate.replace(out)
            return out
    return None


def extract_frames(video: Path, folder: Path, tiempos: list[str]) -> list[Path]:
    frames: list[Path] = []
    if not shutil.which("ffmpeg"):
        print("ffmpeg no está instalado; se omiten fotogramas.", file=sys.stderr)
        return frames
    for i, t in enumerate(tiempos, 1):
        out = folder / f"fotograma-{i:02d}-{t.replace(':', '-')}.jpg"
        proc = run(["ffmpeg", "-y", "-ss", t, "-i", str(video),
                    "-frames:v", "1", "-q:v", "2", str(out)], check=False)
        if proc.returncode == 0 and out.exists():
            frames.append(out)
    return frames


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Descarga video/audio/miniatura/subtítulos de Facebook y genera transcripción.")
    ap.add_argument("url", help="URL de Facebook (video, reel, watch, share…)")
    ap.add_argument("--salida", type=Path, default=Path.home() / "descargas-facebook",
                    help="Carpeta base de salida (def.: ~/descargas-facebook)")
    ap.add_argument("--solo-info", action="store_true",
                    help="Solo muestra metadatos, sin descargar")
    ap.add_argument("--sin-video", action="store_true", help="No descargar el video")
    ap.add_argument("--audio", action="store_true",
                    help="Extraer también el audio en MP3")
    ap.add_argument("--calidad", default="best",
                    help="Altura máxima del video: best, 1080, 720, 480… (def.: best)")
    ap.add_argument("--formato", default="",
                    help="Formato yt-dlp exacto, ej.: sd, hd, 'bv*[height<=720]+ba/b'")
    ap.add_argument("--fotogramas", default="",
                    help="Tiempos separados por comas, ej.: 00:01:31,00:26:18,01:24:55")
    ap.add_argument("--idioma", default="es",
                    help="Idioma para la transcripción con Whisper (def.: es; vacío = auto)")
    ap.add_argument("--cookies-from-browser", default="",
                    help="Usar cookies de tu navegador: chrome, edge, firefox…")
    ap.add_argument("--cookies", type=Path, default=None,
                    help="Archivo cookies.txt propio (formato Netscape)")
    args = ap.parse_args()

    if not shutil.which("yt-dlp"):
        raise SystemExit("Falta yt-dlp. Instálalo con: pip3 install --user -U yt-dlp")

    info = get_info(args.url, args)
    titulo = info.get("title") or "facebook"
    vid = str(info.get("id") or "")
    print(f"Título: {titulo}")
    print(f"Autor: {info.get('uploader') or info.get('channel') or '?'}")
    print(f"Duración: {info.get('duration')} s")
    print(f"URL: {info.get('webpage_url') or args.url}")
    if args.solo_info:
        print(json.dumps({k: info.get(k) for k in
                          ("id", "title", "uploader", "duration", "upload_date",
                           "view_count", "like_count", "webpage_url")},
                         ensure_ascii=False, indent=2))
        return 0

    folder = args.salida / f"{slug(titulo)}-{vid}".strip("-")
    folder.mkdir(parents=True, exist_ok=True)
    print(f"Destino: {folder}", flush=True)
    print("Fase: descargando", flush=True)
    (folder / "metadatos.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    if info.get("description"):
        (folder / "descripcion.txt").write_text(info["description"], encoding="utf-8")

    fmt = args.formato or ("bv*+ba/b" if args.calidad == "best" else
                           f"bv*[height<={args.calidad}]+ba/b[height<={args.calidad}]/b")
    cmd = ["yt-dlp", "--newline", "--no-warnings", "--write-thumbnail", "--write-subs",
           "--write-auto-subs", "--sub-langs", "all", "--convert-subs", "vtt",
           "-f", fmt, "--merge-output-format", "mp4",
           "-o", str(folder / "video.%(ext)s"), *cookie_args(args), args.url]
    if args.sin_video:
        cmd = ["yt-dlp", "--newline", "--no-warnings", "--skip-download", "--write-thumbnail",
               "--write-subs", "--write-auto-subs", "--sub-langs", "all",
               "--convert-subs", "vtt", "-o", str(folder / "video.%(ext)s"),
               *cookie_args(args), args.url]
    proc = run(cmd, check=False)
    if proc.returncode != 0:
        print("Aviso: yt-dlp terminó con error; revisa lo descargado en la carpeta.",
              file=sys.stderr)

    videos = sorted(folder.glob("video.*"))
    video = next((v for v in videos if v.suffix.lower() in
                  (".mp4", ".mkv", ".webm", ".mov")), None)

    audio = None
    if (args.audio or True) and video is not None and shutil.which("ffmpeg"):
        print("Fase: extrayendo audio", flush=True)
        audio = folder / "audio.mp3"
        run(["ffmpeg", "-y", "-i", str(video), "-vn", "-codec:a", "libmp3lame",
             "-q:a", "2", str(audio)], check=False)
        if not audio.exists():
            audio = None

    print("Fase: transcribiendo", flush=True)
    transcripcion = clean_subtitles_to_text(folder)
    fuente_transcripcion = "subtítulos de la fuente" if transcripcion else None
    if transcripcion is None:
        transcripcion = transcribe_with_whisper(folder, audio, args.idioma)
        fuente_transcripcion = "Whisper local" if transcripcion else None
    if transcripcion is None:
        (folder / "transcripcion-PENDIENTE.txt").write_text(
            "No había subtítulos descargables y no se encontró faster-whisper "
            "ni whisper instalados.\n"
            "Para transcribir el audio.mp3 localmente:\n"
            "  pip3 install --user faster-whisper\n"
            "y vuelve a ejecutar la herramienta sobre la misma URL.\n",
            encoding="utf-8")

    frames: list[Path] = []
    if args.fotogramas and video is not None:
        print("Fase: fotogramas", flush=True)
        tiempos = [t.strip() for t in args.fotogramas.split(",") if t.strip()]
        frames = extract_frames(video, folder, tiempos)

    archivos = []
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.name != "manifest.json":
            archivos.append({"nombre": path.name, "bytes": path.stat().st_size,
                             "sha256": sha256(path)})
    manifest = {
        "herramienta": "fb-descargar",
        "fecha_utc": datetime.now(timezone.utc).isoformat(),
        "url_solicitada": args.url,
        "url_canonica": info.get("webpage_url"),
        "id": vid,
        "titulo": titulo,
        "autor": info.get("uploader") or info.get("channel"),
        "duracion_segundos": info.get("duration"),
        "subtitulos_disponibles": sorted((info.get("subtitles") or {}).keys()),
        "subtitulos_automaticos": sorted((info.get("automatic_captions") or {}).keys()),
        "transcripcion": str(transcripcion.name) if transcripcion else None,
        "fuente_transcripcion": fuente_transcripcion,
        "fotogramas": [f.name for f in frames],
        "archivos": archivos,
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nListo en: {folder}")
    for item in archivos:
        print(f"  {item['nombre']}  ({item['bytes']} bytes)")
    if transcripcion:
        print(f"Transcripción: {transcripcion} ({fuente_transcripcion})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
