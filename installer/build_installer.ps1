$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = Join-Path $root '.venv\Scripts\python.exe'
$version = (& $py -c "import heater_app; print(heater_app.__version__)").Trim()

$exe = Join-Path $root 'dist\BluetoothDieselHeaterControl.exe'
$ico = Join-Path $root 'assets\icon.ico'
$inst = Join-Path $PSScriptRoot 'install.ps1'
$uninst = Join-Path $PSScriptRoot 'uninstall.ps1'
foreach ($req in @($exe, $ico, $inst, $uninst)) {
    if (-not (Test-Path $req)) { throw "Missing required file: $req" }
}

$outSetup = Join-Path $root "dist\BluetoothDieselHeaterControl-$version-win64-setup.exe"
if (Test-Path $outSetup) { Remove-Item $outSetup -Force }

$stage = Join-Path $env:TEMP 'bdhc_installer_stage'
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null
Copy-Item $exe (Join-Path $stage 'BluetoothDieselHeaterControl.exe') -Force
Copy-Item $ico (Join-Path $stage 'icon.ico') -Force
Copy-Item $inst (Join-Path $stage 'install.ps1') -Force
Copy-Item $uninst (Join-Path $stage 'uninstall.ps1') -Force

$tmpSetup = Join-Path $stage "BluetoothDieselHeaterControl-$version-win64-setup.exe"
$sedPath = Join-Path $stage 'setup.sed'
$sed = @"
[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=0
HideExtractAnimation=0
UseLongFileName=1
InsideCompressed=0
CAB_FixedSize=0
CAB_ResvCodeSigning=0
RebootMode=N
InstallPrompt=Install Bluetooth Diesel Heater Control $version?
DisplayLicense=
FinishMessage=
TargetName=$tmpSetup
FriendlyName=Bluetooth Diesel Heater Control $version Setup
AppLaunched=powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File install.ps1
PostInstallCmd=<None>
AdminQuietInstCmd=powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File install.ps1 -Silent
UserQuietInstCmd=powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File install.ps1 -Silent
SourceFiles=SourceFiles
[Strings]
FILE0=BluetoothDieselHeaterControl.exe
FILE1=icon.ico
FILE2=install.ps1
FILE3=uninstall.ps1
[SourceFiles]
SourceFiles0=$stage
[SourceFiles0]
%FILE0%=
%FILE1%=
%FILE2%=
%FILE3%=
"@
Set-Content -Path $sedPath -Value $sed -Encoding ascii

$iexpress = Join-Path $env:SystemRoot 'System32\iexpress.exe'
if (-not (Test-Path $iexpress)) { throw "iexpress.exe not found at $iexpress" }

$proc = Start-Process -FilePath $iexpress -ArgumentList @('/N', '/Q', $sedPath) -Wait -PassThru
if ($proc.ExitCode -ne 0 -or -not (Test-Path $tmpSetup)) {
    throw "iexpress failed with exit code $($proc.ExitCode)"
}
Copy-Item $tmpSetup $outSetup -Force
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue

$mb = [math]::Round((Get-Item $outSetup).Length / 1MB, 1)
Write-Host "Built installer: $outSetup ($mb MB)" -ForegroundColor Green
