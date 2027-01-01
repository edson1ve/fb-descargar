@echo off
rem Abre el Descargador de Facebook (interfaz web local, sin consola).
wsl -d Ubuntu -e bash ~/facebook-descargador/arrancar.sh
start http://127.0.0.1:8791/
