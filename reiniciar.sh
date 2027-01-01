#!/usr/bin/env bash
pkill -f '[f]b_web.py' || true
sleep 1
bash "$HOME/facebook-descargador/arrancar.sh"
ss -tln | grep 8791 || true
curl -s -m 5 http://127.0.0.1:8791/api/salud
echo
