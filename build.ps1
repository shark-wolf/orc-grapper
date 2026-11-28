# build.ps1 — Oracle A1 Grabber Windows Nuitka 一键打包脚本（含 OCI 裁剪与编译提速）
# 用法：
#   .\build.ps1                  默认打包为单个独立 exe（自动裁剪 OCI、关闭 LTO、隐藏黑框）
#   .\build.ps1 -DebugConsole    保留控制台黑框，方便排查运行报错
#   .\build.ps1 -Mode standalone 打包为文件夹版本（省去压缩解压，本机联调最快）
#   .\build.ps1 -Clean           打包前先清空 dist 目录
#   .\build.ps1 -EnableLto       开启链接时优化（编译会更慢）
#   .\build.ps1 -SkipTrim        跳过 OCI 模块裁剪（编译耗时显著增加）

[CmdletBinding()]
param(
    [ValidateSet('onefile', 'standalone')]
    [string]$Mode = 'onefile',
    [switch]$DebugConsole,
    [switch]$Clean,
    [switch]$KeepBuild,
    [switch]$EnableLto,
    [switch]$SkipTrim,
    [string]$Icon = ''
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# 强制 Python 全程走 UTF-8，避免 Windows 控制台编码报错
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# 1. 环境检查与依赖同步
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "未找到 uv 命令，请先安装 uv。" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path 'main.py')) {
    Write-Host "当前目录未找到 main.py，请确认 build.ps1 位于项目根目录。" -ForegroundColor Red
    exit 1
}

Write-Host "[1/4] 同步运行与打包依赖..." -ForegroundColor Cyan
uv sync --group dev
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# 2. 裁剪未使用的 OCI 服务模块（大幅缩短 Nuitka 编译耗时并减小体积）
$trimScript = Join-Path $PSScriptRoot 'scripts\trim_oci.py'
if ($SkipTrim) {
    Write-Host "[2/4] 已指定 -SkipTrim，跳过 OCI 模块裁剪。" -ForegroundColor Yellow
} elseif (Test-Path $trimScript) {
    Write-Host "[2/4] 裁剪未使用的 OCI 服务模块..." -ForegroundColor Cyan
    uv run --no-sync python $trimScript
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    uv run --no-sync python -c "import oci; from app.oci_service import OciService; print('OCI trim check passed')"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host "[2/4] 未找到 scripts\trim_oci.py，跳过裁剪（编译耗时会明显增加）。" -ForegroundColor Yellow
}

# 3. 自动读取版本号、图标并组装 Nuitka 参数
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

$exeName = 'OracleA1Grabber.exe'
$consoleMode = if ($DebugConsole) { 'force' } else { 'disable' }
$ltoMode = if ($EnableLto) { 'yes' } else { 'no' }

$nuitkaArgs = @(
    '-m', 'nuitka',
    "--mode=$Mode",
    "--windows-console-mode=$consoleMode",
    "--lto=$ltoMode",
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

Write-Host "[3/4] 开始 Nuitka 编译（模式：$Mode，LTO：$ltoMode，控制台：$consoleMode，版本：$version）..." -ForegroundColor Cyan
$stopwatch = [System.Diagnostics.Stopwatch]::StartNew()

uv run --no-sync python @nuitkaArgs
$exitCode = $LASTEXITCODE
$stopwatch.Stop()

if ($exitCode -ne 0) {
    Write-Host "打包失败（ExitCode=$exitCode），耗时 $([Math]::Round($stopwatch.Elapsed.TotalSeconds, 1)) 秒。" -ForegroundColor Red
    exit $exitCode
}

# 4. 输出产物信息
Write-Host "[4/4] 打包完成！总耗时 $([Math]::Round($stopwatch.Elapsed.TotalSeconds, 1)) 秒。" -ForegroundColor Green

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
