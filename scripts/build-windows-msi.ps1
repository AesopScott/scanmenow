param(
    [switch]$RebuildApp
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$repoRoot = Split-Path -Parent $PSScriptRoot
$distPath = Join-Path $repoRoot "dist"
$msiDistPath = Join-Path $distPath "msi"
$wixBuildPath = Join-Path $repoRoot "build\wix"
$wxsPath = Join-Path $wixBuildPath "ScanMeNow.wxs"
$buildScriptPath = Join-Path $repoRoot "scripts\build-windows-installer.ps1"

function Assert-UnderRepo {
    param([string]$Path)
    $resolvedRepo = [System.IO.Path]::GetFullPath($repoRoot)
    $resolvedPath = [System.IO.Path]::GetFullPath($Path)
    if (-not $resolvedPath.StartsWith($resolvedRepo, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to modify path outside repository: $resolvedPath"
    }
}

Assert-UnderRepo $msiDistPath
Assert-UnderRepo $wixBuildPath

$version = & uv run python -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])"
if (-not $version) {
    throw "Could not read project.version from pyproject.toml"
}

$appTargets = @(
    @{
        Folder = Join-Path $distPath "ScanMeNow-$version"
        Exe = "ScanMeNow-$version.exe"
        Shortcut = "ScanMeNow $version"
        Description = "ScanMeNow scanner"
        DirectoryId = "DesktopAppFolder"
    },
    @{
        Folder = Join-Path $distPath "ScanMeNowServer-$version"
        Exe = "ScanMeNowServer-$version.exe"
        Shortcut = "ScanMeNow Server $version"
        Description = "ScanMeNow browser server"
        DirectoryId = "ServerAppFolder"
    },
    @{
        Folder = Join-Path $distPath "ScanMeNowAgent-$version"
        Exe = "ScanMeNowAgent-$version.exe"
        Shortcut = "ScanMeNow Agent $version"
        Description = "ScanMeNow endpoint agent"
        DirectoryId = "AgentAppFolder"
    }
)

foreach ($target in $appTargets) {
    Assert-UnderRepo $target.Folder
}

if ($RebuildApp) {
    & $buildScriptPath
}

foreach ($target in $appTargets) {
    if (-not (Test-Path (Join-Path $target.Folder $target.Exe))) {
        & $buildScriptPath
        break
    }
}

$wixPath = $null
$wix = Get-Command wix -ErrorAction SilentlyContinue
if ($wix) {
    $wixPath = $wix.Source
} else {
    $candidate = "C:\Program Files\WiX Toolset v7.0\bin\wix.exe"
    if (Test-Path $candidate) {
        $wixPath = $candidate
    }
}

if (-not $wixPath) {
    Write-Host "WiX Toolset CLI was not found."
    Write-Host "Install it with:"
    Write-Host "  winget install --id WiXToolset.WiXCLI -e"
    throw "WiX CLI unavailable; MSI build cannot continue."
}

if (-not (Test-Path $msiDistPath)) {
    New-Item -ItemType Directory -Path $msiDistPath | Out-Null
}
if (-not (Test-Path $wixBuildPath)) {
    New-Item -ItemType Directory -Path $wixBuildPath | Out-Null
}

$msiPath = Join-Path $msiDistPath "ScanMeNow-$version.msi"
if (Test-Path $msiPath) {
    Remove-Item -LiteralPath $msiPath -Force
}

$desktopSource = [System.Security.SecurityElement]::Escape($appTargets[0].Folder)
$serverSource = [System.Security.SecurityElement]::Escape($appTargets[1].Folder)
$agentSource = [System.Security.SecurityElement]::Escape($appTargets[2].Folder)
$wxs = @"
<Wix xmlns="http://wixtoolset.org/schemas/v4/wxs">
  <Package
    Name="ScanMeNow"
    Manufacturer="ScanMeNow"
    Version="$version"
    UpgradeCode="8F6471E0-D197-4F2C-8D78-44A5696B24CA"
    Scope="perUser">

    <MajorUpgrade DowngradeErrorMessage="A newer version of ScanMeNow is already installed." />
    <MediaTemplate EmbedCab="yes" CompressionLevel="none" />

    <StandardDirectory Id="LocalAppDataFolder">
      <Directory Id="ProgramsFolder" Name="Programs">
        <Directory Id="INSTALLFOLDER" Name="ScanMeNowMSI">
          <Directory Id="DesktopAppFolder" Name="ScanMeNow">
            <Files Include="$desktopSource\**" />
          </Directory>
          <Directory Id="ServerAppFolder" Name="ScanMeNowServer">
            <Files Include="$serverSource\**" />
          </Directory>
          <Directory Id="AgentAppFolder" Name="ScanMeNowAgent">
            <Files Include="$agentSource\**" />
          </Directory>
        </Directory>
      </Directory>
    </StandardDirectory>

    <StandardDirectory Id="ProgramMenuFolder">
      <Directory Id="ApplicationProgramsFolder" Name="ScanMeNow">
        <Component Id="ApplicationShortcutComponent" Guid="1B1C3BE4-C205-4DC6-902D-95F7F14E15C9">
          <Shortcut
            Id="ApplicationStartMenuShortcut"
            Name="ScanMeNow $version"
            Description="ScanMeNow desktop scanner"
            Target="[DesktopAppFolder]ScanMeNow-$version.exe"
            WorkingDirectory="DesktopAppFolder" />
          <Shortcut
            Id="ServerStartMenuShortcut"
            Name="ScanMeNow Server $version"
            Description="ScanMeNow browser server"
            Target="[ServerAppFolder]ScanMeNowServer-$version.exe"
            WorkingDirectory="ServerAppFolder" />
          <Shortcut
            Id="AgentStartMenuShortcut"
            Name="ScanMeNow Agent $version"
            Description="ScanMeNow endpoint agent"
            Target="[AgentAppFolder]ScanMeNowAgent-$version.exe"
            WorkingDirectory="AgentAppFolder" />
          <RegistryValue
            Root="HKCU"
            Key="Software\ScanMeNow"
            Name="StartMenuShortcut"
            Type="integer"
            Value="1"
            KeyPath="yes" />
        </Component>
      </Directory>
    </StandardDirectory>
  </Package>
</Wix>
"@

Set-Content -LiteralPath $wxsPath -Value $wxs -Encoding UTF8

Write-Host "Building MSI: $msiPath"
& $wixPath build $wxsPath -arch x64 -out $msiPath

if (-not (Test-Path $msiPath)) {
    throw "WiX did not create $msiPath"
}

Write-Host "Created MSI: $msiPath"
