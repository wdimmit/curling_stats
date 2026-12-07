<#
.SYNOPSIS
  Stage the Windows desktop app: embeddable Python with every package, ffmpeg,
  Deno and the ONNX models, ready for Inno Setup (curling-score.iss).

.DESCRIPTION
  Run from the repository root on Windows, after scripts/export_onnx.py has
  written weights\onnx\*.onnx:

    pwsh packaging/windows/build.ps1 -Version 2026.12.7

  Produces dist\CurlingScore\ (the installed layout, see
  src/curling_score/desktop/app.py) and, when ISCC is found,
  dist\CurlingScore-Setup-<version>.exe.

  The embeddable Python rather than PyInstaller: the pipeline reads some of
  its own module sources (detect/cache.py keys detections on them), and the
  app updates yt-dlp in place with pip, both of which want a real interpreter
  and real files.
#>
param(
  [string]$Version = "dev",
  [string]$Out = "dist",
  [string]$Weights = "weights\onnx",
  [switch]$NoInstaller
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is very slow with it on

# Pinned downloads. Bump deliberately; the worker image pins the same where they overlap.
$PythonVersion = "3.12.10"
$PythonZip = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
$GetPip = "https://bootstrap.pypa.io/get-pip.py"
$FfmpegZip = "https://github.com/GyanD/codexffmpeg/releases/download/7.1.1/ffmpeg-7.1.1-essentials_build.zip"
$DenoZip = "https://github.com/denoland/deno/releases/download/v2.5.2/deno-x86_64-pc-windows-msvc.zip"
$TorchIndex = "https://download.pytorch.org/whl/cpu"
$Packages = @(
  "ultralytics==8.4.143",
  "numpy==2.5.3",
  "av==18.1.1",
  "onnxruntime-directml",
  "pystray",
  "yt-dlp",
  "yt-dlp-ejs"
)
$OpenCv = "opencv-python-headless==5.0.0.93"

$Repo = (Resolve-Path ".").Path
$Stage = Join-Path $Out "CurlingScore"
$Tmp = Join-Path $Out "downloads"
if (Test-Path $Stage) { Remove-Item -Recurse -Force $Stage }
New-Item -ItemType Directory -Force -Path $Stage, $Tmp | Out-Null

function Fetch($url, $name) {
  $dest = Join-Path $Tmp $name
  if (-not (Test-Path $dest)) {
    Write-Host "fetching $url"
    Invoke-WebRequest -Uri $url -OutFile $dest
  }
  return $dest
}

# --- Python -------------------------------------------------------------------
$Py = Join-Path $Stage "python"
Expand-Archive -Force (Fetch $PythonZip "python-embed.zip") $Py
# The embeddable distribution ignores site-packages until its ._pth says otherwise.
$pth = Get-ChildItem $Py -Filter "python*._pth" | Select-Object -First 1
(Get-Content $pth.FullName) -replace "^#\s*import site", "import site" |
  Set-Content $pth.FullName
Add-Content $pth.FullName "Lib\site-packages"
$Python = Join-Path $Py "python.exe"
& $Python (Fetch $GetPip "get-pip.py") --no-warn-script-location
if ($LASTEXITCODE) { throw "get-pip failed" }

function Pip { & $Python -m pip --disable-pip-version-check install --no-warn-script-location @args; if ($LASTEXITCODE) { throw "pip $args failed" } }

# CPU torch: the models run on ONNX Runtime (DirectML); ultralytics still wants
# torch for its letterbox and NMS. A matched pair: torchvision's compiled ops
# are built against one torch (0.29 <-> 2.14; there is no torchvision for 2.15).
Pip "torch==2.14.1" "torchvision==0.29.1" --index-url $TorchIndex
Pip @Packages
# ultralytics pulls in the GUI opencv build as well; keep only the headless one.
& $Python -m pip uninstall -y opencv-python 2>$null
Pip --force-reinstall --no-deps $OpenCv
Pip --no-deps $Repo
# A plain onnxruntime beside the DirectML one would shadow it.
& $Python -m pip uninstall -y onnxruntime 2>$null
& $Python -c "import onnxruntime as o; p = o.get_available_providers(); print(p); assert 'DmlExecutionProvider' in p"
if ($LASTEXITCODE) { throw "onnxruntime-directml is not the onnxruntime installed" }

# --- tools --------------------------------------------------------------------
$ff = Join-Path $Tmp "ffmpeg"
Expand-Archive -Force (Fetch $FfmpegZip "ffmpeg.zip") $ff
New-Item -ItemType Directory -Force -Path (Join-Path $Stage "ffmpeg") | Out-Null
Get-ChildItem $ff -Recurse -Include ffmpeg.exe, ffprobe.exe, LICENSE |
  Copy-Item -Destination (Join-Path $Stage "ffmpeg")
Expand-Archive -Force (Fetch $DenoZip "deno.zip") (Join-Path $Stage "deno")

# --- models -------------------------------------------------------------------
$models = Get-ChildItem $Weights -Filter *.onnx
# Granite's six (stones, receiving, side, broom, spin, release) and the clubs'
# own six (cin1a-11n, cin3a, mv1a, dfw1b, dfw2c, bdfw1).
if ($models.Count -lt 12) { throw "expected the twelve exported models in $Weights; run scripts/export_onnx.py" }
New-Item -ItemType Directory -Force -Path (Join-Path $Stage "weights") | Out-Null
$models | Copy-Item -Destination (Join-Path $Stage "weights")

# --- the rest -----------------------------------------------------------------
& $Python -c @"
from PIL import Image, ImageDraw
im = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.ellipse((16, 16, 240, 240), fill=(200, 30, 40, 255))
d.ellipse((72, 72, 184, 184), fill=(245, 200, 30, 255))
d.ellipse((108, 108, 148, 148), fill=(255, 255, 255, 255))
im.save(r'$Stage\curling.ico', sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)])
"@
@{ version = $Version; built = (Get-Date -Format o); commit = (git rev-parse --short HEAD) } |
  ConvertTo-Json | Set-Content (Join-Path $Stage "app.json")
Copy-Item (Join-Path $PSScriptRoot "THIRD_PARTY_NOTICES.txt") $Stage
Copy-Item (Join-Path $Repo "LICENSE") $Stage
Get-ChildItem $Stage -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force

# Proof the staged app imports and starts its server, before anyone installs it.
& (Join-Path $Py "python.exe") -c "import curling_score.desktop.app, curling_score.analyze; from curling_score.detect import ortbackend; print(ortbackend.device_name())"
if ($LASTEXITCODE) { throw "the staged app does not import" }

$size = (Get-ChildItem $Stage -Recurse | Measure-Object -Sum Length).Sum / 1MB
Write-Host ("staged {0} ({1:N0} MB)" -f $Stage, $size)

# --- installer ----------------------------------------------------------------
if (-not $NoInstaller) {
  $iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
  if (-not $iscc) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
  if (-not (Test-Path $iscc)) { throw "Inno Setup (ISCC.exe) not found; install it or pass -NoInstaller" }
  & $iscc "/DAppVersion=$Version" "/DStage=$((Resolve-Path $Stage).Path)" "/O$((Resolve-Path $Out).Path)" (Join-Path $PSScriptRoot "curling-score.iss")
  if ($LASTEXITCODE) { throw "ISCC failed" }
}
