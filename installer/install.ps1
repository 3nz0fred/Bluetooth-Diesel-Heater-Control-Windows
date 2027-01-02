param(
    [string]$TargetDir = (Join-Path $env:LOCALAPPDATA 'Programs\BluetoothDieselHeaterControl'),
    [switch]$NoShortcuts,
    [switch]$NoRegistry,
    [switch]$Silent
)

$ErrorActionPreference = 'Stop'
$srcDir = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$exeSrc = Join-Path $srcDir 'BluetoothDieselHeaterControl.exe'
$icoSrc = Join-Path $srcDir 'icon.ico'
$uninstSrc = Join-Path $srcDir 'uninstall.ps1'

if (-not (Test-Path $exeSrc)) { throw "Missing $exeSrc" }

New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
$exeDst = Join-Path $TargetDir 'BluetoothDieselHeaterControl.exe'
$icoDst = Join-Path $TargetDir 'icon.ico'
$uninstDst = Join-Path $TargetDir 'uninstall.ps1'

for ($i = 0; $i -lt 25; $i++) {
    $running = Get-Process -Name 'BluetoothDieselHeaterControl' -ErrorAction SilentlyContinue
    if (-not $running) { break }
    Start-Sleep -Milliseconds 200
}

Copy-Item $exeSrc $exeDst -Force
if (Test-Path $icoSrc) { Copy-Item $icoSrc $icoDst -Force }
if (Test-Path $uninstSrc) { Copy-Item $uninstSrc $uninstDst -Force }

$ver = (Get-Item $exeDst).VersionInfo.ProductVersion
if (-not $ver) { $ver = '2.1.2' }

if (-not $NoShortcuts) {
    $shell = New-Object -ComObject WScript.Shell
    $startMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Bluetooth Diesel Heater Control.lnk'
    $desktop = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Bluetooth Diesel Heater Control.lnk'
    foreach ($lnkPath in @($startMenu, $desktop)) {
        $sc = $shell.CreateShortcut($lnkPath)
        $sc.TargetPath = $exeDst
        # CreateShortcut also opens an existing link. Do not retain an old --demo or --dev launch.
        $sc.Arguments = ''
        $sc.WorkingDirectory = $TargetDir
        if (Test-Path $icoDst) { $sc.IconLocation = $icoDst }
        $sc.Save()
    }
}

if (-not $NoRegistry) {
    $regPath = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\BluetoothDieselHeaterControl'
    New-Item -Path $regPath -Force | Out-Null
    Set-ItemProperty -Path $regPath -Name 'DisplayName' -Value 'Bluetooth Diesel Heater Control'
    Set-ItemProperty -Path $regPath -Name 'DisplayVersion' -Value $ver
    Set-ItemProperty -Path $regPath -Name 'Publisher' -Value '3nz0fred'
    Set-ItemProperty -Path $regPath -Name 'InstallLocation' -Value $TargetDir
    if (Test-Path $icoDst) { Set-ItemProperty -Path $regPath -Name 'DisplayIcon' -Value $icoDst }
    Set-ItemProperty -Path $regPath -Name 'UninstallString' -Value "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$uninstDst`""
    Set-ItemProperty -Path $regPath -Name 'NoModify' -Value 1 -Type DWord
    Set-ItemProperty -Path $regPath -Name 'NoRepair' -Value 1 -Type DWord
}

if (-not $Silent) {
    Add-Type -AssemblyName PresentationFramework -ErrorAction SilentlyContinue
    if ([System.Windows.MessageBox]) {
        [System.Windows.MessageBox]::Show(
            "Bluetooth Diesel Heater Control $ver has been installed to:`n$TargetDir",
            'Installation Complete',
            'OK',
            'Information'
        ) | Out-Null
    }
}
