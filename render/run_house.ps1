# 南投家數位孿生外觀渲染 — 5090 工作站
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -File run_house.ps1 -Stage test|full
param([ValidateSet("test","full")][string]$Stage = "test")
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Out  = "D:\AI作品\（家庭）南投家外觀渲染"
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$Blender = (Get-Command blender.exe -ErrorAction SilentlyContinue).Source
if (-not $Blender) {
  $Blender = Get-ChildItem "C:\Program Files\Blender Foundation\*\blender.exe","D:\AI\*\blender.exe","D:\AI\blender*\blender.exe" -ErrorAction SilentlyContinue |
             Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $Blender) { throw "找不到 blender.exe" }
Write-Host "Blender: $Blender"
function Run($args_) {
  $t = Get-Date; Write-Host "## $args_ 開始 $($t.ToString('HH:mm:ss'))"
  & $Blender -b -P "$Here\build_house.py" -- @args_ --out $Out
  if ($LASTEXITCODE -ne 0) { throw "blender exit $LASTEXITCODE" }
  Write-Host "## 結束 用時 $([int]((Get-Date)-$t).TotalSeconds) 秒"
}
if ($Stage -eq "test") {
  # 1 格試算：web 解析度、128 spp，換算 4K 1024 spp 約 ×(4K像素/web像素 3.7)×(1024/128 8) ≈ ×30（adaptive 會更少）
  Run @("--variant","day","--res","web","--samples","128")
  Run @("--variant","night","--res","web","--samples","128")
} else {
  Run @("--variant","day","--res","4k","--samples","1024","--save-blend")
  Run @("--variant","night","--res","4k","--samples","1024")
  Run @("--variant","turntable","--res","1080","--samples","256","--frames","240")
  $ff = (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue).Source
  if ($ff) { & $ff -y -framerate 24 -i "$Out\turntable\frame_%04d.png" -c:v libx264 -crf 16 -pix_fmt yuv420p "$Out\house_turntable.mp4" }
}
Write-Host "# 全部結束 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
