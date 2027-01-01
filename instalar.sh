#!/usr/bin/env bash
# Instala fb-descargar en el WSL/Linux del usuario.
set -euo pipefail
cd "$(dirname "$0")"
DEST="$HOME/facebook-descargador"
mkdir -p "$DEST" "$HOME/bin" "$HOME/descargas-facebook"
for f in fb_descargar.py fb_web.py README.md; do
  [ "$(realpath "$f")" = "$(realpath -m "$DEST/$f")" ] || cp "$f" "$DEST/"
done
cat > "$HOME/bin/fb-descargar" <<'EOF'
#!/usr/bin/env bash
exec python3 "$HOME/facebook-descargador/fb_descargar.py" "$@"
EOF
chmod +x "$HOME/bin/fb-descargar" "$DEST/fb_descargar.py"
if ! command -v yt-dlp >/dev/null 2>&1; then
  echo "Instalando yt-dlp para el usuario…"
  pip3 install --user -U yt-dlp
fi
command -v ffmpeg >/dev/null 2>&1 || echo "AVISO: falta ffmpeg (audio/fotogramas lo necesitan)."
case ":$PATH:" in
  *":$HOME/bin:"*) ;;
  *) echo "AVISO: $HOME/bin no está en tu PATH; añade: export PATH=\"\$HOME/bin:\$PATH\"" ;;
esac
echo "Instalado: $HOME/bin/fb-descargar"
"$HOME/bin/fb-descargar" --help | head -5
