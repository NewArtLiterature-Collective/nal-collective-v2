<#
  本机（Windows）与 anim-worker 服务器之间收发文件。用 Windows 自带的 ssh / scp，私钥只留在本机。

  上传一本书（页面图片 + 分镜文件）：
    powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 up   xiaoyan_m1 -Pages books\xiaoyan -Sb sb_xiaoyan_m1
  在服务器上开始制作（后台运行，断开也不停）：
    powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 run  xiaoyan_m1
  只重做某几个阶段（如只重新合成）：
    powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 run  xiaoyan_m1 -Stages compose
  看进度：
    powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 log  xiaoyan_m1
  取回成片（放到 final_<书>\）：
    powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 get  xiaoyan_m1

  第一次用前，把下面三项改成你自己的（或者每次用 -Key / -User / -Server 参数指定）。
#>
param(
  [Parameter(Mandatory = $true, Position = 0)][ValidateSet("up", "run", "log", "get")][string]$Action,
  [Parameter(Mandatory = $true, Position = 1)][string]$Book,
  [string]$Pages,
  [string]$Sb,
  [string]$Engine = "",
  [string]$Stages = "",
  [string]$Key = "$HOME\.ssh\anim-worker-secret.pem",
  [string]$User = "admin",
  [string]$Server = "47.245.87.237"
)
$ErrorActionPreference = "Stop"
$dst = "/srv/anim/work/$Book"
$target = "$User@$Server"
$sshOpt = @("-i", $Key, "-o", "StrictHostKeyChecking=accept-new")
if (-not (Test-Path $Key)) { throw "找不到私钥文件 $Key（用 -Key 指定，或改脚本开头的默认值）" }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what 失败（退出码 $LASTEXITCODE），上面是 ssh/scp 的报错" } }

switch ($Action) {
  "up" {
    if (-not $Pages -or -not $Sb) { throw "上传需要 -Pages（页面图片文件夹）和 -Sb（分镜输出文件夹）" }
    ssh @sshOpt $target "mkdir -p $dst/pages"; Check "连接服务器"
    $pageFiles = @(Get-ChildItem $Pages -File | Where-Object { $_.Extension -in ".jpg", ".jpeg", ".png" -or $_.Name -eq "text.json" } | ForEach-Object FullName)
    scp @sshOpt $pageFiles "${target}:$dst/pages/"; Check "上传页面"
    $sbFiles = @(Get-ChildItem $Sb -File -Filter "*.json" | Where-Object { $_.Name -ne "usage.json" } | ForEach-Object FullName)
    scp @sshOpt $sbFiles "${target}:$dst/"; Check "上传分镜"
    Write-Host "已上传 $($pageFiles.Count) 张页面、$($sbFiles.Count) 个分镜文件到 $dst"
  }
  "run" {
    $e = if ($Engine) { "-e ENGINE=$Engine" } else { "" }
    $cmd = "cd /srv/anim/repo/anim-worker || exit 1; setsid nohup docker compose run --rm -T -e ANIM_WORK=/work/$Book $e worker $Book $Stages < /dev/null > $dst/run.log 2>&1 &"
    ssh @sshOpt $target $cmd; Check "启动制作"
    Write-Host "已在服务器上开始制作 $Book。看进度：anim.ps1 log $Book"
  }
  "log" { ssh @sshOpt $target "tail -n 30 $dst/run.log" }
  "get" {
    $local = "final_$Book"; New-Item -ItemType Directory -Force $local | Out-Null
    scp @sshOpt "${target}:$dst/final/*.mp4" "$local\"; Check "取回成片"
    Write-Host "成片已取回到 $local\"
  }
}
