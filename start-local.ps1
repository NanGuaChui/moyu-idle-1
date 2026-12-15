param(
    [int]$Port = 3000,
    [switch]$Rebuild
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

function Write-Step {
    param([string]$Message)
    Write-Host "[moyu] $Message" -ForegroundColor Cyan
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
