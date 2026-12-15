# Rebuilds server\scrcpy-server, the scrcpy component that runs on the Streamer, with Telora's GPU color conversion.
# Only needed after changing the .java files or the patch in server\: the result is part of the project.
# Needs git, a JDK (17+) and the Android SDK (platform 35+, build-tools 35+). The scrcpy source is downloaded from GitHub
# and verified; -Source <path> uses an archive that was already downloaded.
param(
    [string]$Source,
    [string]$Sdk = "$env:LOCALAPPDATA\Android\Sdk",
    [string]$Platform = "android-35",
    [string]$BuildTools = "36.0.0"
)
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
$version = "5.1"
$sha256 = "af919613f5676cd5310e5b0a4a9bbf58f8f34dd35ff34f00d3ba5f2d93958763"

$root = Split-Path $PSScriptRoot -Parent
$androidJar = "$Sdk\platforms\$Platform\android.jar"
$tools = "$Sdk\build-tools\$BuildTools"
$temp = Join-Path ([IO.Path]::GetTempPath()) ("telora-" + [guid]::NewGuid())
New-Item -ItemType Directory $temp | Out-Null
try {
    if (-not $Source) {
        $Source = "$temp\scrcpy.tar.gz"
        Invoke-WebRequest "https://github.com/Genymobile/scrcpy/archive/refs/tags/v$version.tar.gz" -OutFile $Source
    }
    if ((Get-FileHash $Source -Algorithm SHA256).Hash -ne $sha256) { throw "Checksum mismatch: $Source" }
    & "$env:SystemRoot\System32\tar.exe" -xzf $Source -C $temp
    $src = "$temp\scrcpy-$version\server\src\main"
    git -C "$temp\scrcpy-$version" apply --whitespace=nowarn "$root\server\scrcpy-$version.patch"
    Copy-Item "$root\server\YuvFeeder.java" "$src\java\com\genymobile\scrcpy\video"
    Copy-Item "$root\server\TeloraApps.java", "$root\server\TeloraText.java" "$src\java\com\genymobile\scrcpy"

    $gen = "$temp\gen"
    New-Item -ItemType Directory "$gen\com\genymobile\scrcpy", "$temp\classes" | Out-Null
    Set-Content "$gen\com\genymobile\scrcpy\BuildConfig.java" @"
package com.genymobile.scrcpy;

public final class BuildConfig {
    public static final boolean DEBUG = false;
    public static final String VERSION_NAME = "$version";
}
"@
    $aidl = "$src\aidl"
    & "$tools\aidl.exe" "-o$gen" "-I$aidl" "$aidl\android\content\IOnPrimaryClipChangedListener.aidl"
    & "$tools\aidl.exe" "-o$gen" "-I$aidl" "-p$Sdk\platforms\$Platform\framework.aidl" "$aidl\android\view\IDisplayWindowListener.aidl"

    $files = Get-ChildItem "$src\java", $gen -Recurse -Filter *.java | ForEach-Object { '"' + $_.FullName.Replace('\', '/') + '"' }
    Set-Content "$temp\sources.txt" $files
    javac -nowarn -encoding UTF-8 -source 8 -target 8 -bootclasspath $androidJar -cp "$tools\core-lambda-stubs.jar" `
        -d "$temp\classes" "@$temp\sources.txt"
    [IO.Compression.ZipFile]::CreateFromDirectory("$temp\classes", "$temp\classes.jar")
    java -cp "$tools\lib\d8.jar" com.android.tools.r8.D8 --release --min-api 21 --lib $androidJar `
        --output "$temp\server.zip" "$temp\classes.jar"
    Copy-Item "$temp\server.zip" "$root\server\scrcpy-server"
    Write-Host "Built server\scrcpy-server"
}
finally { Remove-Item $temp -Recurse -Force }
