# Gera dist\Markshot-Setup.exe  (rode no Windows, dentro de um venv com requirements.txt; Inno Setup 6 instalado)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
python packaging\make_icons.py
pyinstaller --noconfirm --clean --windowed --name markshot --icon assets\logo.ico `
  --add-data "assets\logo.png;assets" --add-data "assets\logo.svg;assets" markshot.py
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" packaging\markshot.iss
Write-Host "OK: dist\Markshot-Setup.exe"
