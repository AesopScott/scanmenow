param(
    [switch]$BuildInstaller
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$repoRoot = Split-Path -Parent $PSScriptRoot
$pyprojectPath = Join-Path $repoRoot "pyproject.toml"
$distPath = Join-Path $repoRoot "dist"

# Read the version first so the executable and its dist folder are named after it
# (e.g. ScanMeNow-0.1.17.exe). Versioned folders also mean a running older build
# never locks the new one.
$version = & uv run python -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])"
if (-not $version) {
    throw "Could not read project.version from $pyprojectPath"
}
$appTargets = @(
    @{
        Name = "ScanMeNow-$version"
        Entry = "src\scanmenow\desktop.py"
    },
    @{
        Name = "ScanMeNowServer-$version"
        Entry = "src\scanmenow\server_desktop.py"
    },
    @{
        Name = "ScanMeNowAgent-$version"
        Entry = "src\scanmenow\agent_desktop.py"
    }
)
$installerDistPath = Join-Path $distPath "installer"
$portableDistPath = Join-Path $distPath "portable"
$specPath = Join-Path $repoRoot "build\pyinstaller"
$issPath = Join-Path $repoRoot "packaging\windows\ScanMeNow.iss"

function Assert-UnderRepo {
    param([string]$Path)
    $resolvedRepo = [System.IO.Path]::GetFullPath($repoRoot)
    $resolvedPath = [System.IO.Path]::GetFullPath($Path)
    if (-not $resolvedPath.StartsWith($resolvedRepo, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to modify path outside repository: $resolvedPath"
    }
}

foreach ($target in $appTargets) {
    Assert-UnderRepo (Join-Path $distPath $target.Name)
}
Assert-UnderRepo $installerDistPath
Assert-UnderRepo $portableDistPath
Assert-UnderRepo $specPath

if (-not (Test-Path $distPath)) {
    New-Item -ItemType Directory -Path $distPath | Out-Null
}
if (-not (Test-Path $specPath)) {
    New-Item -ItemType Directory -Path $specPath | Out-Null
}

foreach ($target in $appTargets) {
    $targetDistPath = Join-Path $distPath $target.Name
    if (Test-Path $targetDistPath) {
        Remove-Item -LiteralPath $targetDistPath -Recurse -Force
    }

    Write-Host "Building $($target.Name) executable..."
    uv run --with pyinstaller pyinstaller `
        --noconfirm `
        --clean `
        --noupx `
        --windowed `
        --name $target.Name `
        --specpath build\pyinstaller `
        --paths src `
        --exclude-module spacy.tests `
        --exclude-module thinc.tests `
        --exclude-module blis.tests `
        --hidden-import win32security `
        --hidden-import win32con `
        --hidden-import pywintypes `
        --collect-submodules send2trash `
        --collect-all scanmenow `
        $target.Entry

    $exePath = Join-Path $targetDistPath "$($target.Name).exe"
    if (-not (Test-Path $exePath)) {
        throw "PyInstaller did not create $exePath"
    }
    Write-Host "Created app executable: $exePath"
}

if (-not (Test-Path $portableDistPath)) {
    New-Item -ItemType Directory -Path $portableDistPath | Out-Null
}
$portablePath = Join-Path $portableDistPath "ScanMeNowPortable-$version.zip"
if (Test-Path $portablePath) {
    Remove-Item -LiteralPath $portablePath -Force
}
$portableSources = foreach ($target in $appTargets) {
    Join-Path $distPath $target.Name
}
Compress-Archive -Path $portableSources -DestinationPath $portablePath -Force
Write-Host "Created portable ZIP: $portablePath"

if (-not $BuildInstaller) {
    Write-Host "Skipping installer build. Pass -BuildInstaller to compile the Inno Setup installer."
    exit 0
}

$isccPath = $null
$iscc = Get-Command iscc -ErrorAction SilentlyContinue
if ($iscc) {
    $isccPath = $iscc.Source
} else {
    $candidatePaths = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    )
    foreach ($candidate in $candidatePaths) {
        if ($candidate -and (Test-Path $candidate)) {
            $isccPath = $candidate
            break
        }
    }
}

if (-not $isccPath) {
    Write-Host ""
    Write-Host "Inno Setup compiler was not found on PATH."
    Write-Host "Install it with:"
    Write-Host "  winget install --id JRSoftware.InnoSetup -e"
    Write-Host ""
    Write-Host "Then rerun:"
    Write-Host "  .\scripts\build-windows-installer.ps1"
    throw "Installer compiler unavailable; executable build completed."
}

if (Test-Path $installerDistPath) {
    Remove-Item -LiteralPath $installerDistPath -Recurse -Force
}
New-Item -ItemType Directory -Path $installerDistPath | Out-Null

Write-Host "Building Windows installer..."
$env:SCANMENOW_VERSION = $version
& $isccPath $issPath

$installerPath = Join-Path $installerDistPath "ScanMeNowSetup-$version.exe"
if (-not (Test-Path $installerPath)) {
    throw "Inno Setup did not create $installerPath"
}

Write-Host "Created installer: $installerPath"
