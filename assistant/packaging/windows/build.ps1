$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $RootDir

$Version = if ($env:FRIDAY_VERSION) { $env:FRIDAY_VERSION } else { "0.1.0" }
$PythonBin = if ($env:PYTHON_BIN) { $env:PYTHON_BIN } else { "python" }

Write-Host "==> Generating app icons..."
& $PythonBin assets/generate_icons.py

Write-Host "==> Building Friday.exe (onedir) with PyInstaller..."
& $PythonBin -m PyInstaller --noconfirm --clean packaging/friday.spec

$Iscc = Get-Command iscc -ErrorAction SilentlyContinue
if ($null -ne $Iscc) {
    Write-Host "==> Compiling Inno Setup per-user installer..."
    & $Iscc.Source "/DMyAppVersion=$Version" packaging/windows/installer.iss
} else {
    Write-Host "==> Inno Setup (iscc) not found on PATH; skipping .exe installer step."
}
