# Registra el servidor COM de FEMM 4.2 (femm.ActiveFEMM) en la vista de
# 64 bits del registro, para que pyfemm funcione con Python de 64 bits.
# Tambien corrige la ruta obsoleta de la vista de 32 bits.
# Requiere ejecutarse como administrador (lo relanza con UAC si hace falta).
param([string]$FemmExe = "D:\Programas\femm42\bin\femm.exe")

$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$esAdmin = (New-Object Security.Principal.WindowsPrincipal($id)).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $esAdmin) {
    Start-Process powershell -Verb RunAs -Wait -ArgumentList `
        "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -FemmExe `"$FemmExe`""
    exit
}

if (-not (Test-Path $FemmExe)) {
    Write-Host "ERROR: no existe $FemmExe"
    Write-Host "Edita la ruta en este script o pasa -FemmExe <ruta>."
    pause
    exit 1
}

$clsid = "{0A35D5BD-DCA9-4C39-9512-1D89A1A37047}"
foreach ($vista in @("64", "32")) {
    reg add "HKLM\SOFTWARE\Classes\CLSID\$clsid" /ve /d "femm.ActiveFEMM" /f /reg:$vista | Out-Null
    reg add "HKLM\SOFTWARE\Classes\CLSID\$clsid\LocalServer32" /ve /d "$FemmExe" /f /reg:$vista | Out-Null
    reg add "HKLM\SOFTWARE\Classes\CLSID\$clsid\ProgID" /ve /d "femm.ActiveFEMM" /f /reg:$vista | Out-Null
    Write-Host "Registrado femm.ActiveFEMM (vista $vista bits) -> $FemmExe"
}
reg add "HKLM\SOFTWARE\Classes\femm.ActiveFEMM" /ve /d "femm.ActiveFEMM" /f | Out-Null
reg add "HKLM\SOFTWARE\Classes\femm.ActiveFEMM\CLSID" /ve /d "$clsid" /f | Out-Null
Write-Host "Listo."
