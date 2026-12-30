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
  处理没过质检的镜头（审核页里每个镜头都给了现成命令）：
    powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 fix  xiaoyan -Shot V04a -Action prompt -Text "只有两个孩子"
    （-Action accept 接受现版本 / prompt 补充要求重做 / engine 换引擎，配 -Engine wan / still 退回原画）
  用户审核（改图和旁白做好后服务器会停下，出 final\confirm_<书>.html，先 get 取回）：
    powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 confirm xiaoyan                         全部确认，开始生成视频
    powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 confirm xiaoyan -Notes notes_xiaoyan.json 提交修改意见（只能一轮）
  取回成片和审核页（放到 final_<书>\）：
    powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 get  xiaoyan_m1

  第一次用前，把下面三项改成你自己的（或者每次用 -Key / -User / -Server 参数指定）。
#>
param(
  [Parameter(Mandatory = $true, Position = 0)][ValidateSet("up", "run", "log", "get", "fix", "confirm")][string]$Command,
  [Parameter(Mandatory = $true, Position = 1)][string]$Book,
  [string]$Pages,
  [string]$Sb,
  [string]$Engine = "",
  [string]$Stages = "",
  [string]$Shot = "",
  [ValidateSet("", "accept", "prompt", "engine", "still")][string]$Action = "",
  [string]$Text = "",
  [string]$Notes = "",
  [string]$Key = "$HOME\.ssh\anim-worker-secret.pem",
  [string]$User = "admin",
  [string]$Server = "47.245.87.237"
)
$ErrorActionPreference = "Stop"
$dst = "/srv/anim/work/$Book"
$target = "$User@$Server"
$sshOpt = @("-i", $Key, "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4", "-o", "ConnectTimeout=20")
if (-not (Test-Path $Key)) { throw "找不到私钥文件 $Key（用 -Key 指定，或改脚本开头的默认值）" }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what 失败（退出码 $LASTEXITCODE），上面是 ssh/scp 的报错" } }

function StartRun($stagesToRun) {
  $e = if ($Engine) { "-e ENGINE=$Engine" } else { "" }
  $cmd = "cd /srv/anim/repo/anim-worker || exit 1; setsid nohup docker compose run --rm -T -e ANIM_WORK=/work/$Book $e worker $Book $stagesToRun < /dev/null > $dst/run.log 2>&1 &"
  ssh @sshOpt $target $cmd; Check "启动制作"
}

switch ($Command) {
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
    StartRun $Stages
    Write-Host "已在服务器上开始制作 $Book。看进度：anim.ps1 log $Book"
  }
  "fix" {
    if (-not $Shot -or -not $Action) { throw "fix 需要 -Shot（镜头号）和 -Action（accept / prompt / engine / still）" }
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Text))
    $extra = ""
    if ($Action -eq "prompt") { if (-not $Text) { throw "prompt 需要 -Text" }; $extra = "--text-b64 $b64" }
    if ($Action -eq "engine") { if (-not $Engine) { throw "engine 需要 -Engine" }; $extra = "--engine $Engine" }
    $fixCmd = "cd /srv/anim/repo/anim-worker && docker compose run --rm -T -e ANIM_WORK=/work/$Book --entrypoint python3 worker /app/pipeline/fix.py $Book $Shot $Action $extra"
    $next = (ssh @sshOpt $target $fixCmd | Select-Object -Last 1); Check "处理镜头"
    $Engine = ""          # 换引擎只针对这个镜头，不改全书的主镜头模式
    StartRun $next
    Write-Host "已处理 $Shot（$Action），服务器在后台重做受影响的部分并重新合成：$next"
    Write-Host "看进度：anim.ps1 log $Book；完成后 anim.ps1 get $Book 取回成片和新的审核页"
  }
  "confirm" {
    $arg = ""
    if ($Notes) {
      if (-not (Test-Path $Notes)) { throw "找不到修改意见文件 $Notes" }
      scp @sshOpt $Notes "${target}:$dst/notes_upload.json"; Check "上传修改意见"
      $arg = "--notes /work/$Book/notes_upload.json"
    }
    $cCmd = "cd /srv/anim/repo/anim-worker && docker compose run --rm -T -e ANIM_WORK=/work/$Book --entrypoint python3 worker /app/pipeline/cust_review.py confirm $Book $arg"
    $next = (ssh @sshOpt $target $cCmd | Select-Object -Last 1); Check "确认"
    StartRun $next
    if ($Notes) { Write-Host "已提交修改意见，服务器在重做相关改图和旁白，完成后 get 取回新的审核页（这一次只能确认）" }
    else { Write-Host "已确认，服务器开始生成视频。看进度：anim.ps1 log $Book" }
  }
  "log" { ssh @sshOpt $target "tail -n 30 $dst/run.log" }
  "get" {
    $local = "final_$Book"; New-Item -ItemType Directory -Force $local | Out-Null
    # 断点续传：先列出服务器上每个文件的大小；本机已有同样大小的跳过；没取完的 .part 用 sftp reget 从断开处接着取。
    # 卡住或断线（ServerAlive 一分钟没响应即断开）就重试，最多 5 次，每次都从已取到的位置继续。只取文件，审核数据子文件夹跳过。
    $list = @(ssh @sshOpt $target "find $dst/final -maxdepth 1 -type f -printf '%s %f\n'"); Check "列出成片"
    $batch = [System.IO.Path]::GetTempFileName()
    foreach ($line in $list) {
      if (-not $line.Trim()) { continue }
      $size = [int64]($line.Split(' ', 2)[0]); $f = $line.Split(' ', 2)[1]
      $out = Join-Path $local $f; $part = "$out.part"
      if ((Test-Path $out) -and (Get-Item $out).Length -eq $size) { Write-Host "已有 $f，跳过"; continue }
      $ok = $false
      for ($i = 1; $i -le 5 -and -not $ok; $i++) {
        $have = if (Test-Path $part) { (Get-Item $part).Length } else { 0 }
        Write-Host ("取回 $f（第 $i 次，已有 {0:N1} / {1:N1} MB）" -f ($have / 1MB), ($size / 1MB))
        Set-Content -Path $batch -Value "reget `"$dst/final/$f`" `"$(((Resolve-Path $local).Path -replace '\\', '/'))/$f.part`"" -Encoding ascii
        sftp @sshOpt -q -b $batch $target | Out-Null
        if ((Test-Path $part) -and (Get-Item $part).Length -eq $size) { Move-Item -Force $part $out; $ok = $true }
        elseif ((Test-Path $part) -and (Get-Item $part).Length -gt $size) { Remove-Item -Force $part }   # 服务器上的文件变短了（重新生成过）：从头取
      }
      if (-not $ok) { Remove-Item -Force $batch; throw "取回 $f 没有完成，已取到的部分保留着，稍后再运行 get 会接着取" }
    }
    Remove-Item -Force $batch
    Write-Host "成片已取回到 $local\"
    if (Test-Path "$local\confirm_$Book.html") { Write-Host "用户审核页：$local\confirm_$Book.html" }
    if (Test-Path "$local\review_$Book.html") { Write-Host "审核页：$local\review_$Book.html（用浏览器打开，按里面的命令处理没过质检的镜头）" }
  }
}
