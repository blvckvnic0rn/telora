# Builds the Windows release, from anywhere:   .\scripts\build.ps1
#   dist\Telora\Telora.exe              the app (no Python needed on the target PC)
#   dist\Telora-<version>-windows.zip   portable version
#   dist\Telora-<version>-setup.exe     installer (needs Inno Setup 6.3+: winget install JRSoftware.InnoSetup)
# -NoInstaller skips the zip and the installer.
param([switch]$NoInstaller)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path vendor\scrcpy\scrcpy.exe)) { & .\scripts\fetch_scrcpy.ps1 }
$version = python -c "import telora; print(telora.__version__)"
python -m telora.icon telora\assets\icon.ico | Out-Null
python -m PyInstaller --noconfirm --clean `
    --name Telora `
    --windowed `
    --icon telora\assets\icon.ico `
    --add-data "vendor\scrcpy;vendor\scrcpy" `
    --add-data "server\scrcpy-server;server" `
    --add-data "telora\ui;telora\ui" `
    --collect-submodules webview `
    --hidden-import pystray._win32 `
    --exclude-module numpy `
    --exclude-module setuptools `
    scripts\entry.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Copy-Item LICENSE, THIRD-PARTY-NOTICES.md dist\Telora\
Write-Host "Built dist\Telora\Telora.exe"
if ($NoInstaller) { return }

$zip = "dist\Telora-$version-windows.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path dist\Telora\* -DestinationPath $zip
Write-Host "Built $zip"

$iscc = @(
    (Get-Command iscc -ErrorAction SilentlyContinue).Source,
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) {
    Write-Warning "Inno Setup not found: installer skipped (winget install JRSoftware.InnoSetup)"
    return
}
& $iscc /Q "/DAppVersion=$version" installer\Telora.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Write-Host "Built dist\Telora-$version-setup.exe"
