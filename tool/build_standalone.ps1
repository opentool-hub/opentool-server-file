[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$DepsOnly,
    [string]$VcpkgRoot,
    [string]$QtRoot
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$BuildRoot = Join-Path $Root "build"
$RecollToolsRoot = Join-Path $Root "vendor\recoll-tools"
$PythonVersion = "3.12"
$VcpkgCommit = "5b698638c97b4610044a254347d571f823e56557"
$VcpkgTriplet = "x64-windows-static-md"
$QtVersion = "6.8.2"
$QtArchitecture = "win64_msvc2022_64"
$XapianVersion = "1.4.26"

if (-not $VcpkgRoot) { $VcpkgRoot = Join-Path $BuildRoot "vcpkg" }
if (-not $QtRoot) { $QtRoot = Join-Path $BuildRoot "qt" }

function Stop-Build([string]$Message) {
    throw "ERROR: $Message"
}

function Find-CommandPath([string]$Name) {
    $command = Get-Command $Name -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    return $null
}

function Install-WingetPackage(
    [string]$Id,
    [string]$Label,
    [string[]]$ExtraArguments = @()
) {
    $winget = Find-CommandPath "winget"
    if (-not $winget) {
        Stop-Build "$Label is missing and winget is unavailable; install it manually"
    }
    Write-Host "Installing $Label with winget..."
    $arguments = @(
        "install", "--id", $Id, "--exact",
        "--accept-package-agreements", "--accept-source-agreements"
    ) + $ExtraArguments
    & $winget @arguments | Out-Host
    if ($LASTEXITCODE -ne 0) { Stop-Build "winget failed to install $Label" }
}

function Get-Python312 {
    $launcher = Find-CommandPath "py"
    if ($launcher) {
        $path = & $launcher "-$PythonVersion" -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $path) { return $path.Trim() }
    }
    foreach ($name in @("python", "python3")) {
        $command = Find-CommandPath $name
        if ($command) {
            $probe = & $command -c "import sys; print(sys.executable if sys.version_info[:2] == (3, 12) else '')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $probe) { return $probe.Trim() }
        }
    }
    $fallback = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
    if (Test-Path $fallback) { return $fallback }
    return $null
}

function Ensure-Python {
    $python = Get-Python312
    if (-not $python -and -not $Check) {
        Install-WingetPackage "Python.Python.3.12" "Python 3.12 x64" @("--scope", "user")
        $python = Get-Python312
    }
    if (-not $python) { Stop-Build "Python 3.12 x64 is required" }
    $architecture = & $python -c "import platform; print(platform.architecture()[0])"
    if ($LASTEXITCODE -ne 0 -or $architecture.Trim() -ne "64bit") {
        Stop-Build "the selected Python must be 64-bit: $python"
    }
    return $python
}

function Ensure-Git {
    $git = Find-CommandPath "git"
    if (-not $git -and -not $Check) {
        Install-WingetPackage "Git.Git" "Git"
        $candidate = Join-Path $env:ProgramFiles "Git\cmd\git.exe"
        if (Test-Path $candidate) { $git = $candidate }
    }
    if (-not $git) { Stop-Build "Git is required" }
    return $git
}

function Find-VsDevCmd {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
    if (-not (Test-Path $vswhere)) { return $null }
    $installation = & $vswhere -latest -products * `
        -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 `
        -property installationPath
    if (-not $installation) { return $null }
    $devCmd = Join-Path ($installation.Trim()) "Common7\Tools\VsDevCmd.bat"
    if (Test-Path $devCmd) { return $devCmd }
    return $null
}

function Ensure-VisualStudio {
    $devCmd = Find-VsDevCmd
    if (-not $devCmd -and -not $Check) {
        $override = "--wait --quiet --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended --add Microsoft.VisualStudio.Component.VC.CMake.Project"
        Install-WingetPackage "Microsoft.VisualStudio.2022.BuildTools" "Visual Studio 2022 Build Tools" @("--override", $override)
        $devCmd = Find-VsDevCmd
    }
    if (-not $devCmd) {
        Stop-Build "Visual Studio 2022 Build Tools with the Desktop C++ workload are required"
    }
    return $devCmd
}

function Import-VsEnvironment([string]$DevCmd) {
    $lines = & $env:ComSpec /d /s /c "`"$DevCmd`" -no_logo -arch=x64 -host_arch=x64 && set"
    if ($LASTEXITCODE -ne 0) { Stop-Build "failed to initialize the VS2022 x64 environment" }
    foreach ($line in $lines) {
        if ($line -match '^([^=]+)=(.*)$') {
            Set-Item -Path "Env:$($Matches[1])" -Value $Matches[2]
        }
    }
    foreach ($name in @("cl", "nmake", "cmake")) {
        if (-not (Find-CommandPath $name)) {
            Stop-Build "VS2022 environment did not provide $name"
        }
    }
}

function Assert-RecollSource([string]$Git) {
    $sourceRoot = Join-Path $Root "vendor\recoll"
    $sourceDir = Join-Path $sourceRoot "src"
    $manifestPath = Join-Path $Root "vendor\recoll-source.json"
    foreach ($path in @(
        (Join-Path $sourceDir "meson.build"),
        (Join-Path $sourceDir "qmake\librecoll.pro"),
        (Join-Path $sourceDir "common\autoconfig-win.h"),
        (Join-Path $sourceDir "python\recoll\pyrecoll.cpp"),
        (Join-Path $sourceDir "RECOLL-VERSION.txt"),
        $manifestPath
    )) {
        if (-not (Test-Path $path)) { Stop-Build "vendored Recoll source is incomplete: $path" }
    }
    $manifest = Get-Content $manifestPath -Raw | ConvertFrom-Json
    $actualVersion = (Get-Content (Join-Path $sourceDir "RECOLL-VERSION.txt") -Raw).Trim()
    if ($manifest.version -ne $actualVersion) {
        Stop-Build "Recoll manifest version $($manifest.version) does not match source version $actualVersion"
    }
    if ((Test-Path (Join-Path $sourceRoot ".git")) -and $manifest.revision) {
        $actualRevision = (& $Git -C $sourceRoot rev-parse HEAD).Trim()
        if ($LASTEXITCODE -ne 0 -or $actualRevision -ne $manifest.revision) {
            Stop-Build "Recoll manifest revision does not match vendor\recoll"
        }
    }
    Write-Host "Recoll source: $actualVersion ($($manifest.revision))"
}

function Assert-RecollTools {
    $sourcesManifestPath = Join-Path $RecollToolsRoot "sources.json"
    $archive = Join-Path $RecollToolsRoot "sources\xapian-core-$XapianVersion.tar.xz"
    foreach ($path in @(
        $sourcesManifestPath,
        (Join-Path $RecollToolsRoot "vcpkg.json"),
        (Join-Path $RecollToolsRoot "vcpkg-configuration.json"),
        (Join-Path $RecollToolsRoot "ports\xapian\portfile.cmake"),
        $archive
    )) {
        if (-not (Test-Path $path)) { Stop-Build "vendored Recoll tool input is missing: $path" }
    }
    $sourcesManifest = Get-Content $sourcesManifestPath -Raw | ConvertFrom-Json
    $xapian = @($sourcesManifest.sources | Where-Object { $_.name -eq "xapian-core" })[0]
    if (-not $xapian -or $xapian.version -ne $XapianVersion -or -not $xapian.sha256) {
        Stop-Build "sources.json must declare xapian-core $XapianVersion with a SHA-256"
    }
    $expectedHash = $xapian.sha256.ToLowerInvariant()
    $actualHash = (Get-FileHash -Algorithm SHA256 $archive).Hash.ToLowerInvariant()
    if ($actualHash -ne $expectedHash) {
        Stop-Build "vendored Xapian SHA-256 mismatch: expected $expectedHash, found $actualHash"
    }
    Write-Host "Recoll tools: Xapian $XapianVersion ($actualHash)"
}

function Ensure-Vcpkg([string]$Git) {
    $executable = Join-Path $VcpkgRoot "vcpkg.exe"
    $prefix = Join-Path $VcpkgRoot "installed\$VcpkgTriplet"
    $ready = (Test-Path $executable) -and
        (Test-Path (Join-Path $prefix "include\libxml2\libxml\parser.h")) -and
        (Test-Path (Join-Path $prefix "include\libxslt\xslt.h")) -and
        (Test-Path (Join-Path $prefix "include\xapian.h"))
    if ($Check) {
        if (-not $ready) { Stop-Build "vcpkg source dependencies are not built under $VcpkgRoot" }
        return $executable
    }
    if (-not (Test-Path (Join-Path $VcpkgRoot ".git"))) {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $VcpkgRoot) | Out-Null
        Write-Host "Fetching pinned vcpkg source..."
        & $Git clone https://github.com/microsoft/vcpkg.git $VcpkgRoot
        if ($LASTEXITCODE -ne 0) { Stop-Build "failed to clone vcpkg" }
    }
    & $Git -C $VcpkgRoot checkout --detach $VcpkgCommit
    if ($LASTEXITCODE -ne 0) { Stop-Build "failed to select pinned vcpkg commit" }
    if (-not (Test-Path $executable)) {
        & (Join-Path $VcpkgRoot "bootstrap-vcpkg.bat") -disableMetrics
        if ($LASTEXITCODE -ne 0) { Stop-Build "vcpkg bootstrap failed" }
    }
    Write-Host "Building Recoll dependencies from the vendored vcpkg manifest..."
    $installRoot = Join-Path $VcpkgRoot "installed"
    Push-Location $RecollToolsRoot
    try {
        & $executable install --triplet $VcpkgTriplet "--x-install-root=$installRoot"
        if ($LASTEXITCODE -ne 0) { Stop-Build "vcpkg dependency build failed" }
    } finally {
        Pop-Location
    }
    return $executable
}

function Ensure-Qmake([string]$Python) {
    $qmake = Join-Path $QtRoot "$QtVersion\msvc2022_64\bin\qmake.exe"
    if ($Check) {
        if (-not (Test-Path $qmake)) { Stop-Build "Qt $QtVersion qmake is missing: $qmake" }
        return $qmake
    }
    if (-not (Test-Path $qmake)) {
        $bootstrap = Join-Path $BuildRoot "windows-bootstrap-venv"
        if (-not (Test-Path (Join-Path $bootstrap "Scripts\python.exe"))) {
            & $Python -m venv $bootstrap
            if ($LASTEXITCODE -ne 0) { Stop-Build "failed to create the Windows bootstrap venv" }
        }
        $bootstrapPython = Join-Path $bootstrap "Scripts\python.exe"
        & $bootstrapPython -m pip install --disable-pip-version-check aqtinstall | Out-Host
        if ($LASTEXITCODE -ne 0) { Stop-Build "failed to install aqtinstall" }
        Write-Host "Installing Qt $QtVersion qmake toolchain..."
        & $bootstrapPython -m aqt install-qt windows desktop $QtVersion $QtArchitecture -O $QtRoot | Out-Host
        if ($LASTEXITCODE -ne 0) { Stop-Build "Qt installation failed" }
    }
    if (-not (Test-Path $qmake)) { Stop-Build "qmake was not found after Qt installation: $qmake" }
    return $qmake
}

$Git = Ensure-Git
$PythonExe = Ensure-Python
$VsDevCmd = Ensure-VisualStudio
Assert-RecollSource $Git
Assert-RecollTools

if (-not $Check) { New-Item -ItemType Directory -Force -Path $BuildRoot | Out-Null }
Import-VsEnvironment $VsDevCmd
$null = Ensure-Vcpkg $Git
$Qmake = Ensure-Qmake $PythonExe

if ($Check) {
    Write-Host "Windows source-build environment is ready."
    exit 0
}
if ($DepsOnly) {
    Write-Host "Windows source-build dependencies are ready."
    exit 0
}

$BuildVenv = Join-Path $Root ".venv-windows-cp312"
$BuildPython = Join-Path $BuildVenv "Scripts\python.exe"
if (-not (Test-Path $BuildPython)) {
    & $PythonExe -m venv $BuildVenv
    if ($LASTEXITCODE -ne 0) { Stop-Build "failed to create the Windows build venv" }
}

Push-Location $Root
try {
    & $BuildPython "tool\build_recoll_windows.py" `
        --python $BuildPython `
        --qmake $Qmake `
        --vcpkg-root $VcpkgRoot `
        --triplet $VcpkgTriplet
    if ($LASTEXITCODE -ne 0) { Stop-Build "Recoll Windows source build failed" }

    $env:RECOLL_WINDOWS_PACKAGE = Join-Path $Root "build\recoll-windows-extension\package\recoll"
    $env:RECOLL_WINDOWS_RUNTIME = Join-Path $Root "build\recoll-runtime-windows"
    $env:OTS_BUILD_VENV = ".venv-windows-cp312"
    & $BuildPython "tool\build_binary.py"
    if ($LASTEXITCODE -ne 0) { Stop-Build "standalone build failed" }
} finally {
    Pop-Location
}
