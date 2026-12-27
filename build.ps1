param(
    [switch]$SkipTests
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'

function Write-Step($text) {
    Write-Host ""
    Write-Host "==> $text" -ForegroundColor Cyan
}

function Fail($text) {
    Write-Host $text -ForegroundColor Red
    exit 1
}

# a. virtualenv
Write-Step 'Checking virtual environment'
if (-not (Test-Path $py)) {
    Write-Host 'Creating .venv ...'
    & python -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail 'ERROR: could not create virtual environment.' }
    & $py -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { Fail 'ERROR: pip upgrade failed.' }
    & $py -m pip install -r requirements-dev.txt
    if ($LASTEXITCODE -ne 0) { Fail 'ERROR: installing requirements-dev.txt failed.' }
} else {
    Write-Host '.venv already present.'
}

# b. tests
if (-not $SkipTests) {
    Write-Step 'Running tests'
    & $py -m pytest -q
    if ($LASTEXITCODE -ne 0) { Fail 'ERROR: tests failed. Aborting build.' }
} else {
    Write-Step 'Skipping tests (-SkipTests)'
}

# c. icon (assets\icon.ico is the shared Bluetooth Diesel Heater Control logo; only draw a fallback if it's missing)
if (Test-Path (Join-Path $PSScriptRoot 'assets\icon.ico')) {
    Write-Step 'Using assets\icon.ico'
} else {
    Write-Step 'Generating icon'
    & $py (Join-Path $PSScriptRoot 'tools\make_icon.py')
    if ($LASTEXITCODE -ne 0) { Fail 'ERROR: icon generation failed.' }
}

# d. clean
Write-Step 'Cleaning old build output'
if (Test-Path 'build') { Remove-Item -Recurse -Force 'build' }
if (Test-Path 'dist\BluetoothDieselHeaterControl.exe') { Remove-Item -Force 'dist\BluetoothDieselHeaterControl.exe' }

# d2. version + revision stamp (shown in Settings > About and the .exe file properties)
Write-Step 'Stamping version and revision'
$version = (& $py -c "import heater_app; print(heater_app.__version__)").Trim()
$rev = (git rev-parse --short HEAD 2>$null)
if (-not $rev) { $rev = 'nogit' }
elseif (git status --porcelain -- heater_app main.py 2>$null) { $rev = "$rev-modified" }
$date = Get-Date -Format 'yyyy-MM-dd'
Set-Content 'heater_app\_build.py' "REVISION = '$rev'`nBUILD_DATE = '$date'`n" -Encoding utf8
$v = (($version -split '[-+]')[0].Split('.') + @('0', '0', '0'))[0..2] | ForEach-Object { [int]$_ }
$tuple = "($($v[0]), $($v[1]), $($v[2]), 0)"
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=$tuple, prodvers=$tuple, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', '3nz0fred'),
      StringStruct('FileDescription', 'Bluetooth Diesel Heater Control: diesel heater Bluetooth controller'),
      StringStruct('FileVersion', '$version+$rev'),
      StringStruct('InternalName', 'BluetoothDieselHeaterControl'),
      StringStruct('LegalCopyright', 'Copyright (C) 2026 3nz0fred. MIT License'),
      StringStruct('OriginalFilename', 'BluetoothDieselHeaterControl.exe'),
      StringStruct('ProductName', 'Bluetooth Diesel Heater Control'),
      StringStruct('ProductVersion', '$version')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@ | Set-Content 'build_version_info.txt' -Encoding utf8
Write-Host "Version $version, revision $rev, built $date"

# e. PyInstaller
Write-Step 'Building BluetoothDieselHeaterControl.exe with PyInstaller'
& $py -m PyInstaller --noconfirm --clean --onefile --windowed --name BluetoothDieselHeaterControl `
    --icon assets\icon.ico --version-file build_version_info.txt `
    --add-data "heater_app\web;heater_app\web" `
    --add-data "assets\icon.ico;assets" `
    --add-data "THIRD_PARTY_NOTICES.md;." `
    --collect-all webview --collect-all bleak --collect-submodules winrt `
    --hidden-import clr main.py
if ($LASTEXITCODE -ne 0) { Fail 'ERROR: PyInstaller failed.' }

# f. result
Write-Step 'Done'
$exe = Join-Path $PSScriptRoot 'dist\BluetoothDieselHeaterControl.exe'
if (-not (Test-Path $exe)) { Fail "ERROR: expected output not found: $exe" }
$mb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
$release = Join-Path $PSScriptRoot "dist\BluetoothDieselHeaterControl-$version-win64.exe"
Copy-Item $exe $release -Force
Write-Host "Built: $exe ($mb MB)" -ForegroundColor Green
Write-Host "Release copy: $release (version $version, revision $rev)" -ForegroundColor Green
