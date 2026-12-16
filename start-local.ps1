param(
    [int]$Port = 3000,
    [switch]$Rebuild,
    [switch]$BackendOnly
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

function Write-Step {
    param([string]$Message)
    Write-Host "[moyu] $Message" -ForegroundColor Cyan
}

function Get-BunExe {
    # nvm 在 PATH 里放了会报错的 bun.exe/bun.cmd 占位符，不能靠 Get-Command bun 判断。
    # 直接定位 npm 全局安装的 bun 包里的真实二进制。
    $npmRoot = & npm root -g
    $exe = Join-Path $npmRoot 'bun\bin\bun.exe'
    if (Test-Path -LiteralPath $exe) {
        try {
            $out = & $exe --version 2>&1
            if ($LASTEXITCODE -eq 0 -and $out -match '^\d+\.\d+\.\d+') { return $exe }
        }
        catch { }
    }
    return $null
}

function Ensure-Bun {
    $exe = Get-BunExe
    if ($exe) { return $exe }
    Write-Step '未找到 bun，开始安装...'
    & npm install -g bun
    $exe = Get-BunExe
    if (-not $exe) {
        Write-Host '[moyu] bun 安装失败，请手动安装: https://bun.sh' -ForegroundColor Red
        return $null
    }
    return $exe
}

function Ensure-Pm2 {
    if (Get-Command pm2 -ErrorAction SilentlyContinue) { return $true }
    Write-Step '未找到 pm2，开始安装...'
    & npm install -g pm2
    if (-not (Get-Command pm2 -ErrorAction SilentlyContinue)) {
        Write-Host '[moyu] pm2 安装失败，请手动安装: npm install -g pm2' -ForegroundColor Red
        return $false
    }
    return $true
}

function Start-Backend {
    Write-Step '检查后台运行环境（bun / pm2）...'
    $bunExe = Ensure-Bun
    if (-not $bunExe) { return }
    if (-not (Ensure-Pm2)) { return }

    $backendDir = Join-Path $PSScriptRoot 'childProcess\run-task-standalone'
    $envFile = Join-Path $backendDir '.env.development'
    if (-not (Test-Path -LiteralPath $envFile)) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot '.env.development') -Destination $envFile -Force
        Write-Step '已为后台进程生成环境配置'
    }
    # 直接逐个启动，绕开原 ecosystem 里把 "bun ..." 整条写进 script 导致的 Script not found，
    # 以及 script:'bun' 命中 nvm 的 bun.cmd 占位符被 node 当 JS 解析的问题。bun 用绝对路径。
    $entries = @(
        @{ name = 'task_local'; args = @('--env-file=.env.development', './src/process/runUserTaskProcessZSet.ts') },
        @{ name = 'battle_local'; args = @('--env-file=.env.development', './src/process/runBattleProcess.ts', '--group=0', '--groupCount=1') },
        @{ name = 'kitty_local_zset'; args = @('--env-file=.env.development', './src/process/runKittyTaskProcessZSet.ts') },
        @{ name = 'fishing_zset_local'; args = @('--env-file=.env.development', './src/process/runFishingProcess.ts') },
        @{ name = 'battle_outcome_worker_local'; args = @('--env-file=.env.development', './src/process/battleOutcomeWorker.ts') },
        @{ name = 'dispatch_quest_local'; args = @('--env-file=.env.development', './src/cron/dispatchQuest.ts') }
    )
    $failed = 0
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    Push-Location -LiteralPath $backendDir
    try {
        foreach ($entry in $entries) {
            & pm2 delete $entry.name 2>$null | Out-Null
            & pm2 start $bunExe --name $entry.name -- ($entry.args)
            if ($LASTEXITCODE -ne 0) { $failed++ }
        }
    }
    finally {
        Pop-Location
        $ErrorActionPreference = $prevEap
    }
    if ($failed -gt 0) {
        Write-Host "[moyu] 后台进程有 $failed 个启动失败，请用 pm2 list 查看" -ForegroundColor Red
    }
    else {
        Write-Step '后台进程已启动（任务/战斗/猫咪/垂钓/任务派发）'
    }
}

$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
$pythonArgs = @()
if (-not $pythonCommand) {
    $pythonCommand = Get-Command py -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        $pythonArgs += '-3'
    }
}
if (-not $pythonCommand) {
    Write-Host '[moyu] 未找到 Python，请先安装 Python 或确认 python 在 PATH 中' -ForegroundColor Red
    exit 1
}

$python = $pythonCommand.Source
$envFile = Join-Path $PSScriptRoot '.env.development'
$nuxtPackage = Join-Path $PSScriptRoot 'node_modules\nuxt\package.json'
$mysqld = Join-Path $PSScriptRoot '.local-runtime\mysql-8.0.42-winx64\bin\mysqld.exe'
$redisServer = Join-Path $PSScriptRoot '.local-runtime\redis\redis-server.exe'

if ($BackendOnly) {
    Start-Backend
    return
}

$required = @($envFile, $nuxtPackage, $mysqld, $redisServer)
$missing = @($required | Where-Object { -not (Test-Path -LiteralPath $_) })

if ($missing.Count -gt 0) {
    Write-Step '环境不完整，开始初始化并启动...'
    & $python @pythonArgs 'deploy-local.py' --port $Port
}
else {
    Write-Step '环境已存在，直接启动...'
    $outputFile = Join-Path $PSScriptRoot '.output\server\index.mjs'
    if (-not (Test-Path -LiteralPath $outputFile)) {
        Write-Step '未找到编译产物，将自动编译...'
        $Rebuild = $true
    }
    elseif (-not $Rebuild) {
        $answer = Read-Host '是否重新编译生产版本？[y/N，默认 N 直接使用已有产物]'
        if ($answer -match '^(y|Y|yes|YES)$') {
            $Rebuild = $true
        }
    }
    $startArgs = @('start-local.py', '--port', $Port)
    if ($Rebuild) {
        $startArgs += '--rebuild'
    }
    & $python @pythonArgs @startArgs
}

$code = $LASTEXITCODE
if ($code -ne 0) {
    Write-Host "[moyu] 启动失败，退出码: $code" -ForegroundColor Red
    exit $code
}

Start-Backend

Write-Step "启动完成: http://localhost:$Port/login"
$ips = @()
try {
    $ips = @(Get-NetIPAddress -AddressFamily IPv4 | Where-Object {
        $_.IPAddress -ne '127.0.0.1' -and $_.IPAddress -notlike '169.254.*'
    } | Select-Object -ExpandProperty IPAddress)
}
catch {
    $ips = @([System.Net.Dns]::GetHostAddresses([System.Net.Dns]::GetHostName()) |
        Where-Object { $_.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork -and $_.ToString() -ne '127.0.0.1' } |
        ForEach-Object { $_.ToString() })
}
foreach ($ip in $ips) {
    Write-Host "[moyu] 局域网地址: http://${ip}:$Port/login" -ForegroundColor Green
}
if ($ips.Count -eq 0) {
    Write-Host '[moyu] 未检测到局域网 IPv4 地址' -ForegroundColor Yellow
}
