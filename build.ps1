# build.ps1 — Oracle A1 Grabber Windows Nuitka 一键打包脚本
# 用法：
#   .\build.ps1                  默认打包为单个独立 exe（隐藏控制台黑框）
#   .\build.ps1 -DebugConsole    保留控制台黑框，方便排查运行报错
#   .\build.ps1 -Mode standalone 打包为文件夹版本（启动更快，适合调试缺文件问题）
#   .\build.ps1 -Clean           打包前先清空 dist 目录

[CmdletBinding()]
param(
    [ValidateSet('onefile', 'standalone')]
    [string]$Mode = 'onefile',
    [switch]$DebugConsole,
    [switch]$Clean,
    [switch]$KeepBuild,
    [string]$Icon = ''
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# 1. 环境检查与依赖同步
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "未找到 uv 命令，请先安装 uv。" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path 'main.py')) {
    Write-Host "当前目录未找到 main.py，请确认 build.ps1 位于项目根目录。" -ForegroundColor Red
    exit 1
}

Write-Host "[1/3] 同步运行与打包依赖..." -ForegroundColor Cyan
uv sync --group dev
if (Test-Path 'scripts\trim_oci.py') {
    uv run python scripts\trim_oci.py
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# 2. 自动读取版本号与可选图标
$version = '1.0.0'
if (Test-Path 'pyproject.toml') {
    $tomlText = Get-Content 'pyproject.toml' -Raw -Encoding UTF8
    if ($tomlText -match '(?m)^version\s*=\s*"([^"]+)"') {
        $version = $Matches[1]
    }
}
$winVersion = if ($version -match '^\d+\.\d+\.\d+$') { "$version.0" } else { '1.0.0.0' }

if (-not $Icon) {
    foreach ($candidate in @('assets\icon.ico', 'icon.ico')) {
        if (Test-Path $candidate) {
            $Icon = $candidate
            break
        }
    }
}

$outputDir = Join-Path $PSScriptRoot 'dist'
if ($Clean -and (Test-Path $outputDir)) {
    Remove-Item $outputDir -Recurse -Force
}

# 3. 组装 Nuitka 编译参数
$exeName = 'OracleA1Grabber.exe'
$consoleMode = if ($DebugConsole) { 'force' } else { 'disable' }

$nuitkaArgs = @(
    '-m', 'nuitka',
    "--mode=$Mode",
    "--windows-console-mode=$consoleMode",
    '--enable-plugin=pyside6',
    '--include-package-data=oci',
    '--assume-yes-for-downloads',
    "--output-dir=$outputDir",
    "--output-filename=$exeName",
    '--product-name=Oracle A1 Grabber',
    "--file-version=$winVersion",
    "--product-version=$winVersion",
    '--file-description=Oracle Cloud Always Free A1 Desktop Grabber'
)

if ($Mode -eq 'onefile' -and -not $KeepBuild) {
    $nuitkaArgs += '--remove-output'
}

if (Test-Path 'assets') {
    Write-Host "检测到资源目录：assets（将自动内嵌到程序包）" -ForegroundColor DarkGray
    $nuitkaArgs += '--include-data-dir=assets=assets'
}

if ($Icon -and (Test-Path $Icon)) {
    Write-Host "检测到应用图标：$Icon" -ForegroundColor DarkGray
    $nuitkaArgs += "--windows-icon-from-ico=$Icon"
}

$nuitkaArgs += 'main.py'

Write-Host "[2/3] 开始 Nuitka 编译（模式：$Mode，控制台：$consoleMode，版本：$version）..." -ForegroundColor Cyan
$stopwatch = [System.Diagnostics.Stopwatch]::StartNew()

uv run python @nuitkaArgs
$exitCode = $LASTEXITCODE
$stopwatch.Stop()

if ($exitCode -ne 0) {
    Write-Host "打包失败（ExitCode=$exitCode），耗时 $([Math]::Round($stopwatch.Elapsed.TotalSeconds, 1)) 秒。" -ForegroundColor Red
    exit $exitCode
}

# 4. 输出产物信息
Write-Host "[3/3] 打包完成！总耗时 $([Math]::Round($stopwatch.Elapsed.TotalSeconds, 1)) 秒。" -ForegroundColor Green

if ($Mode -eq 'onefile') {
    $targetExe = Join-Path $outputDir $exeName
    if (Test-Path $targetExe) {
        $sizeMB = [Math]::Round((Get-Item $targetExe).Length / 1MB, 2)
        Write-Host "独立可执行文件：$targetExe （${sizeMB} MB）" -ForegroundColor Green
    }
} else {
    $distFolder = Join-Path $outputDir 'main.dist'
    Write-Host "文件夹版输出目录：$distFolder" -ForegroundColor Green
}
