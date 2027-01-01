# Publica el Descargador de Facebook SOLO en la IP Tailscale de este equipo.
# Windows (100.x.y.z:8791) -> WSL (8791), firewall limitado a la tailnet.
# Requiere PowerShell como administrador. Re-ejecutar si cambia la IP del WSL.
$ErrorActionPreference = 'Stop'
$tsIp = (tailscale ip -4 | Select-Object -First 1).Trim()
$wslIp = ((wsl -d Ubuntu -e bash -lc 'hostname -I') -split '\s+')[0].Trim()
Write-Host "Tailscale: $tsIp  WSL: $wslIp  puerto: 8791"
netsh interface portproxy delete v4tov4 listenaddress=$tsIp listenport=8791 | Out-Null
netsh interface portproxy add v4tov4 listenaddress=$tsIp listenport=8791 connectaddress=$wslIp connectport=8791 | Out-Null
$rule = 'fb-descargar-tailscale-8791'
Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $rule -Direction Inbound -Action Allow `
  -Protocol TCP -LocalAddress $tsIp -LocalPort 8791 `
  -RemoteAddress '100.64.0.0/10' | Out-Null
netsh interface portproxy show v4tov4
Write-Host "Listo: http://$tsIp`:8791/"
