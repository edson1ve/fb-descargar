# fb-descargar para Windows: llama a la herramienta instalada en el WSL.
# Uso: .\fb-descargar.ps1 [--solo-info] [--fotogramas 00:01:31,00:26:18] 'URL'
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Argumentos)
$distro = if ($env:FB_WSL_DISTRO) { $env:FB_WSL_DISTRO } else { "Ubuntu" }
wsl -d $distro -e bash -lc "~/bin/fb-descargar $($Argumentos -join ' ')"
