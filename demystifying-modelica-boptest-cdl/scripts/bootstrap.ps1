<#
.SYNOPSIS
  Turnkey Windows setup and smoke test for the HVAC controls course.

.DESCRIPTION
  Installs the course tools if missing (EnergyPlus 26.1, OpenStudio 3.11,
  OpenModelica 1.26, Buildings 13.0.1, modelica-json, Python env with pybog
  from PyPI), then smoke-tests every lesson and prints PASS / FAIL / SKIP per
  lesson. Exits nonzero if any lesson fails.

  Normal Framework JavaScript hooks are the default target of Lesson 4.
  Niagara Workbench and Unity are optional and off by default.

.PARAMETER SkipInstall
  Do not install anything; only check tools and run the smoke tests.
.PARAMETER TestOnly
  Same as -SkipInstall.
.PARAMETER WithWorkbench
  Also look for a Niagara Workbench install (optional; skipped if absent).
.PARAMETER WithUnity
  Also run the Unity editor builds for Lesson 5 (optional; skipped if absent).
  Without it, Lesson 5 uses the prebuilt WebGL viewer.
.PARAMETER PythonVersion
  Python version for the .venv (default 3.12, matching CI).
#>
[CmdletBinding()]
param(
    [switch]$SkipInstall,
    [switch]$TestOnly,
    [switch]$WithWorkbench,
    [switch]$WithUnity,
    [string]$PythonVersion = "3.12"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo
if ($TestOnly) { $SkipInstall = $true }

$EnergyPlusVersion = "26.1.0"
$EnergyPlusUrl = "https://github.com/NREL/EnergyPlus/releases/download/v26.1.0/EnergyPlus-26.1.0-6f2e40d102-Windows-x86_64.zip"
$OpenStudioUrl = "https://github.com/NREL/OpenStudio/releases/download/v3.11.0/OpenStudio-3.11.0%2B241b8abb4d-Windows.tar.gz"
$ModelicaJsonRev = "9f6ec3daa095189ba5f1b1860a07bb40ec68990a"
$Tools = Join-Path $HOME "cdl-lab-tools"
$Downloads = Join-Path $env:TEMP "dmb-bootstrap"
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"
$Results = New-Object System.Collections.Generic.List[object]

function Write-Step([string]$Text) { Write-Host ""; Write-Host "== $Text" -ForegroundColor Cyan }
function Add-Result([string]$Name, [string]$Status, [string]$Detail = "") {
    $Results.Add([pscustomobject]@{ Lesson = $Name; Status = $Status; Detail = $Detail })
}
function Test-Command([string]$Name) { [bool](Get-Command $Name -ErrorAction SilentlyContinue) }

function Find-EnergyPlus {
    if ($env:ENERGYPLUS_DIR -and (Test-Path (Join-Path $env:ENERGYPLUS_DIR "energyplus.exe"))) { return $env:ENERGYPLUS_DIR }
    $hit = Get-ChildItem "C:\" -Directory -Filter "EnergyPlusV*" -ErrorAction SilentlyContinue |
        Where-Object { Test-Path (Join-Path $_.FullName "energyplus.exe") } | Sort-Object Name -Descending | Select-Object -First 1
    if ($hit) { return $hit.FullName }
    $local = Join-Path $env:LOCALAPPDATA "Programs"
    $hit = Get-ChildItem $local -Directory -Filter "EnergyPlusV*" -ErrorAction SilentlyContinue |
        Where-Object { Test-Path (Join-Path $_.FullName "energyplus.exe") } | Sort-Object Name -Descending | Select-Object -First 1
    if ($hit) { return $hit.FullName }
    return $null
}
function Find-OpenStudio {
    if ($env:OPENSTUDIO_DIR -and (Test-Path (Join-Path $env:OPENSTUDIO_DIR "bin\openstudio.exe"))) { return $env:OPENSTUDIO_DIR }
    foreach ($root in @("C:\", (Join-Path $env:LOCALAPPDATA "Programs"))) {
        $hit = Get-ChildItem $root -Directory -Filter "openstudio-*" -ErrorAction SilentlyContinue |
            Where-Object { Test-Path (Join-Path $_.FullName "bin\openstudio.exe") } | Sort-Object Name -Descending | Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    return $null
}
function Find-Omc {
    if ($env:OMC_EXE -and (Test-Path $env:OMC_EXE)) { return $env:OMC_EXE }
    $cmd = Get-Command omc -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $hit = Get-ChildItem "C:\Program Files" -Directory -Filter "OpenModelica*" -ErrorAction SilentlyContinue |
        ForEach-Object { Join-Path $_.FullName "bin\omc.exe" } | Where-Object { Test-Path $_ } | Sort-Object -Descending | Select-Object -First 1
    return $hit
}

function Install-ArchiveTool([string]$Url, [string]$Archive, [string]$Target, [string]$Marker) {
    New-Item -ItemType Directory -Force -Path $Downloads | Out-Null
    $file = Join-Path $Downloads $Archive
    if (-not (Test-Path $file)) {
        Write-Host "Downloading $Url"
        Invoke-WebRequest -Uri $Url -OutFile $file -UseBasicParsing
    }
    $stage = Join-Path $Downloads ([IO.Path]::GetFileNameWithoutExtension($Archive) + "-stage")
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    tar -xf $file -C $stage
    # Release archives contain one top-level folder; flatten it into the target.
    $inner = Get-ChildItem $stage | Select-Object -First 1
    $source = if ((Get-ChildItem $stage).Count -eq 1 -and $inner.PSIsContainer) { $inner.FullName } else { $stage }
    New-Item -ItemType Directory -Force -Path $Target | Out-Null
    Get-ChildItem $source -Force | Move-Item -Destination $Target -Force
    Remove-Item $stage -Recurse -Force
    if (-not (Test-Path (Join-Path $Target $Marker))) { throw "Install into $Target did not produce $Marker" }
}

function Install-OpenModelica {
    if (Test-Command winget) {
        Write-Host "Installing OpenModelica with winget (approve the Windows admin prompt if shown)"
        winget install --id OpenModelica.OpenModelica.Official -e --silent --accept-package-agreements --accept-source-agreements --disable-interactivity | Out-Host
        if (Find-Omc) { return }
    }
    Write-Host "winget unavailable or install failed; running the official installer"
    New-Item -ItemType Directory -Force -Path $Downloads | Out-Null
    $exe = Join-Path $Downloads "OpenModelica-setup.exe"
    Invoke-WebRequest -Uri "https://build.openmodelica.org/omc/builds/windows/releases/1.26/3/64bit/OpenModelica-v1.26.3-64bit.exe" -OutFile $exe -UseBasicParsing
    Start-Process -FilePath $exe -ArgumentList "/S" -Verb RunAs -Wait
}

# ---------------------------------------------------------------- install
Write-Step "Prerequisites"
foreach ($c in @("git", "uv", "node", "npm.cmd", "tar")) {
    if (-not (Test-Command $c)) {
        if ($SkipInstall) { throw "$c not found on PATH" }
        if ($c -eq "uv") { winget install --id astral-sh.uv -e --silent --accept-package-agreements --accept-source-agreements | Out-Host }
        elseif ($c -eq "node" -or $c -eq "npm.cmd") { winget install --id OpenJS.NodeJS.LTS -e --silent --accept-package-agreements --accept-source-agreements | Out-Host }
        elseif ($c -eq "git") { winget install --id Git.Git -e --silent --accept-package-agreements --accept-source-agreements | Out-Host }
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
        if (-not (Test-Command $c)) { throw "$c is still missing after install. Install it and rerun." }
    }
    Write-Host "found $c"
}

$ep = Find-EnergyPlus
if (-not $ep -and -not $SkipInstall) {
    Write-Step "Installing EnergyPlus $EnergyPlusVersion"
    $target = "C:\EnergyPlusV26-1-0"
    try { New-Item -ItemType Directory -Force -Path $target | Out-Null } catch { $target = Join-Path $env:LOCALAPPDATA "Programs\EnergyPlusV26-1-0" }
    Install-ArchiveTool $EnergyPlusUrl "energyplus.zip" $target "energyplus.exe"
    $ep = Find-EnergyPlus
}
$os = Find-OpenStudio
if (-not $os -and -not $SkipInstall) {
    Write-Step "Installing OpenStudio 3.11.0"
    $target = "C:\openstudio-3.11.0"
    try { New-Item -ItemType Directory -Force -Path $target | Out-Null } catch { $target = Join-Path $env:LOCALAPPDATA "Programs\openstudio-3.11.0" }
    Install-ArchiveTool $OpenStudioUrl "openstudio.tar.gz" $target "bin\openstudio.exe"
    $os = Find-OpenStudio
}
$omc = Find-Omc
if (-not $omc -and -not $SkipInstall) {
    Write-Step "Installing OpenModelica"
    Install-OpenModelica
    $omc = Find-Omc
}
if ($ep) { $env:ENERGYPLUS_DIR = $ep }
if ($os) { $env:OPENSTUDIO_DIR = $os }
if ($omc) { $env:OMC_EXE = $omc }
Write-Host "EnergyPlus:  $ep"
Write-Host "OpenStudio:  $os"
Write-Host "OpenModelica: $omc"

if ($omc) {
    $buildings = Join-Path $env:APPDATA ".openmodelica\libraries\Buildings 13.0.1\package.mo"
    if (-not (Test-Path $buildings) -and -not $SkipInstall) {
        Write-Step "Installing Buildings 13.0.1"
        & $omc (Join-Path $Repo "labs\tutorial02\install.mos") | Out-Null
    }
    if (Test-Path $buildings) { Write-Host "Buildings 13.0.1: installed" } else { Write-Host "Buildings 13.0.1: missing" }
}

if (-not $SkipInstall) {
    Write-Step "Python environment (.venv, Python $PythonVersion)"
    if (-not (Test-Path $VenvPython)) { uv venv --python $PythonVersion .venv | Out-Host }
    uv pip install --python $VenvPython -r requirements.txt -r labs/tutorial05/requirements.txt FMPy "pybog>=0.3.1" | Out-Host

    Write-Step "modelica-json (Lesson 4 CXF export)"
    $mj = Join-Path $Tools "modelica-json"
    $lib = Join-Path $Tools "libraries"
    New-Item -ItemType Directory -Force -Path $lib | Out-Null
    if (-not (Test-Path (Join-Path $mj ".git"))) { git clone -q https://github.com/lbl-srg/modelica-json.git $mj }
    git -C $mj checkout -q --detach $ModelicaJsonRev
    if (-not (Test-Path (Join-Path $mj "node_modules"))) { npm.cmd --prefix $mj install --no-audit --no-fund | Out-Null }
    $installed = Join-Path $env:APPDATA ".openmodelica\libraries\Buildings 13.0.1"
    if ((Test-Path $installed) -and -not (Test-Path (Join-Path $lib "Buildings"))) {
        New-Item -ItemType Junction -Path (Join-Path $lib "Buildings") -Target $installed | Out-Null
    }
}
if (-not (Test-Path $VenvPython)) { throw ".venv is missing. Run without -SkipInstall first." }
$env:MODELICA_JSON_APP = Join-Path $Tools "modelica-json\app.js"
$env:BUILDINGS_LIBRARY_ROOT = Join-Path $Tools "libraries"
$env:PYTHONIOENCODING = "utf-8"

# ---------------------------------------------------------------- smoke tests
function Invoke-Lesson([string]$Name, [string[]]$Arguments, [string]$PassPattern = "PASS", [string]$RequirePattern = "") {
    $log = Join-Path $Downloads ("smoke-" + ($Name -replace '[^A-Za-z0-9]', '_') + ".log")
    New-Item -ItemType Directory -Force -Path $Downloads | Out-Null
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & $VenvPython @Arguments *> $log
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prev
    $text = if (Test-Path $log) { Get-Content $log -Raw } else { "" }
    $secs = [int]$sw.Elapsed.TotalSeconds
    if ($code -ne 0) { Add-Result $Name "FAIL" "exit $code, see $log"; return }
    if ($text -match "(?m)^SKIP:" -and $text -notmatch [regex]::Escape($PassPattern)) { Add-Result $Name "SKIP" (($text -split "\r?\n" | Where-Object { $_ -match "^SKIP:" } | Select-Object -First 1) + " ($secs s)"); return }
    if ($RequirePattern -and $text -notmatch $RequirePattern) { Add-Result $Name "FAIL" "missing '$RequirePattern', see $log"; return }
    if ($text -notmatch $PassPattern) { Add-Result $Name "FAIL" "no PASS line, see $log"; return }
    Add-Result $Name "PASS" "$secs s"
}

Write-Step "Smoke tests"
New-Item -ItemType Directory -Force -Path $Downloads | Out-Null
$prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
& $VenvPython -m unittest discover -s tests *> (Join-Path $Downloads "smoke-unit.log")
$unit = $LASTEXITCODE
$ErrorActionPreference = $prev
Add-Result "unit tests" $(if ($unit -eq 0) { "PASS" } else { "FAIL" }) $(if ($unit -eq 0) { "" } else { "see $Downloads\smoke-unit.log" })

Invoke-Lesson "0 EnergyPlus GL14 calibration" @("labs/tutorial00/run_all.py")
Invoke-Lesson "1 OpenStudio house" @("labs/tutorial01/run_all.py")
Invoke-Lesson "2 CDL basics and FMU" @("labs/tutorial02/run_all.py")
Invoke-Lesson "3 CDL FMU drives EnergyPlus" @("labs/tutorial03/run_all.py")
Invoke-Lesson "4 CDL to NF hooks (pybog path)" @("labs/tutorial04/run_all.py", "--compare-fmu") "PASS: Lesson 4 complete" "generated JS matched both FMU calls"
$bogSource = Join-Path $Repo "labs\tutorial04\results\bog_source.txt"
if ((Test-Path $bogSource) -and ((Get-Content $bogSource -Raw).Trim() -ne "pybog")) {
    $Results | Where-Object { $_.Lesson -like "4 *" } | ForEach-Object { $_.Detail += "; .bog from teaching fallback (modelica-json/pybog not found)" }
}
Invoke-Lesson "5 viewer data and live stream" @("labs/tutorial05/run_all.py")

# Lesson 5 prebuilt WebGL viewer (no Unity needed)
$webgl = Join-Path $Repo "labs\tutorial05\webgl\index.html"
if (Test-Path $webgl) {
    $port = 5095
    $server = Start-Process $VenvPython -ArgumentList "labs/tutorial05/flask_app.py", "--port", "$port" -PassThru -WindowStyle Hidden
    Start-Sleep -Seconds 4
    $bad = @()
    foreach ($u in @("/", "/Build/webgl.loader.js", "/Build/webgl.wasm.gz", "/StreamingAssets/geometry.json", "/StreamingAssets/results_meta.json", "/StreamingAssets/results_zone_temps.bin", "/StreamingAssets/results_surf_temps.bin", "/StreamingAssets/results_heat.bin", "/StreamingAssets/results_cool.bin")) {
        try { $r = Invoke-WebRequest "http://127.0.0.1:$port$u" -UseBasicParsing -TimeoutSec 20; if ($r.StatusCode -ne 200) { $bad += $u } }
        catch { $bad += $u }
    }
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force }
    if ($bad.Count -eq 0) { Add-Result "5 prebuilt WebGL viewer" "PASS" "all viewer files served" }
    else { Add-Result "5 prebuilt WebGL viewer" "FAIL" ("not served: " + ($bad -join ", ")) }
} else {
    Add-Result "5 prebuilt WebGL viewer" "SKIP" "labs/tutorial05/webgl/index.html not present"
}

if ($WithUnity) {
    $unity = $env:UNITY_EXE
    if (-not $unity) { $unity = Get-ChildItem "C:\Program Files\Unity\Hub\Editor\*\Editor\Unity.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName }
    if ($unity) { Invoke-Lesson "5 Unity editor build" @("labs/tutorial05/run_all.py", "--unity") }
    else { Add-Result "5 Unity editor build" "SKIP" "-WithUnity set but Unity editor not found" }
} else {
    Add-Result "5 Unity editor build" "SKIP" "optional; pass -WithUnity (prebuilt WebGL viewer used instead)"
}

Invoke-Lesson "6 generated code walkthrough" @("labs/tutorial06/run_all.py")
Invoke-Lesson "7 two FMU instances" @("labs/tutorial07/run_all.py")
if (Test-Path (Join-Path $Repo "labs\tutorial08\blast.py")) {
    Invoke-Lesson "8 CDL functional performance testing (actuators + NF hook)" @("labs/tutorial08/run_all.py")
} else {
    Add-Result "8 CDL FPT" "SKIP" "optional lesson"
}
Invoke-Lesson "9 BOPTEST digital twin" @("labs/tutorial09/run_all.py")
Write-Host "Lesson 10 moved to https://github.com/normalframework/nf-hvac-functional-test"
Invoke-Lesson "12 offline field comparison" @("labs/tutorial12/run_all.py")

if ($WithWorkbench) {
    $wb = Get-ChildItem "C:\Niagara" -Directory -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($wb) { Add-Result "Niagara Workbench" "SKIP" "Workbench found at $($wb.FullName); open labs/tutorial04/results/HeatingThermostat.bog by hand" }
    else { Add-Result "Niagara Workbench" "SKIP" "-WithWorkbench set but no Niagara install found" }
} else {
    Add-Result "Niagara Workbench" "SKIP" "optional; pass -WithWorkbench (Lesson 4 targets Normal Framework hooks by default)"
}

# ---------------------------------------------------------------- summary
Write-Host ""
Write-Host "Smoke test summary" -ForegroundColor Cyan
$Results | Format-Table -AutoSize Lesson, Status, Detail | Out-String -Width 200 | Write-Host
$failed = @($Results | Where-Object { $_.Status -eq "FAIL" })
$passed = @($Results | Where-Object { $_.Status -eq "PASS" }).Count
$skipped = @($Results | Where-Object { $_.Status -eq "SKIP" }).Count
Write-Host "$passed PASS, $skipped SKIP, $($failed.Count) FAIL"
if ($failed.Count -gt 0) { exit 1 }
exit 0

