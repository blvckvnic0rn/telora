# Downloads scrcpy (with adb) from its official GitHub releases into vendor\scrcpy and verifies its SHA-256.
# -Zip <path> uses an archive that was already downloaded.
param([string]$Zip)
$ErrorActionPreference = "Stop"
$version = "5.1"
$sha256 = "c605b06a5875f54dcceecc499dcee0eca0e3102ecfacf738660c12dbcbdc78d4"

$root = Split-Path $PSScriptRoot -Parent
$target = Join-Path $root "vendor\scrcpy"
$temp = Join-Path ([IO.Path]::GetTempPath()) ("telora-" + [guid]::NewGuid())
New-Item -ItemType Directory $temp | Out-Null
try {
    if (-not $Zip) {
        $Zip = Join-Path $temp "scrcpy.zip"
        Invoke-WebRequest "https://github.com/Genymobile/scrcpy/releases/download/v$version/scrcpy-win64-v$version.zip" -OutFile $Zip
    }
    if ((Get-FileHash $Zip -Algorithm SHA256).Hash -ne $sha256) { throw "Checksum mismatch: $Zip" }
    Expand-Archive $Zip "$temp\out"
    if (Test-Path $target) { Remove-Item $target -Recurse -Force }
    New-Item -ItemType Directory (Split-Path $target) -Force | Out-Null
    Move-Item "$temp\out\scrcpy-win64-v$version" $target
    Write-Host "scrcpy $version ready in $target"
}
finally { Remove-Item $temp -Recurse -Force }
