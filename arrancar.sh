#!/usr/bin/env bash
# Arranca la interfaz web local si no está corriendo.
if pgrep -f '[f]b_web.py' >/dev/null; then
  echo "ya corriendo"
else
  nohup python3 "$HOME/facebook-descargador/fb_web.py" \
    > "$HOME/facebook-descargador/web.log" 2>&1 &
  sleep 2
  echo "arrancado"
fi
curl -s http://127.0.0.1:8791/api/salud
echo
