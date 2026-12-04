param(
    [string]$TargetDir = (Join-Path $env:LOCALAPPDATA 'Programs\BluetoothDieselHeaterControl'),
    [switch]$Silent
)

$ErrorActionPreference = 'Stop'

$startMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Bluetooth Diesel Heater Control.lnk'
$desktop = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Bluetooth Diesel Heater Control.lnk'
foreach ($lnk in @($startMenu, $desktop)) {
    if (Test-Path $lnk) { Remove-Item $lnk -Force -ErrorAction SilentlyContinue }
}

$regPath = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\BluetoothDieselHeaterControl'
if (Test-Path $regPath) { Remove-Item $regPath -Recurse -Force -ErrorAction SilentlyContinue }

if (Test-Path $TargetDir) {
    Remove-Item $TargetDir -Recurse -Force -ErrorAction SilentlyContinue
}

if (-not $Silent) {
    Write-Host 'Bluetooth Diesel Heater Control has been uninstalled.'
}
