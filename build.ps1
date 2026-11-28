name: Build Desktop App (Windows & macOS)

on:
  # 推送形如 v1.0.0 的标签时，自动构建双端并发布 GitHub Release
  push:
    tags:
      - 'v*'
  # 在 GitHub Actions 页面随时手动触发
  workflow_dispatch:
    inputs:
      win_mode:
        description: 'Windows 打包模式'
        type: choice
        default: 'onefile'
        options:
          - onefile
          - standalone
      debug_console:
        description: 'Windows 保留控制台黑框（排查报错时勾选）'
        type: boolean
        default: false

permissions:
  contents: write

# 全局强制 Python 使用 UTF-8，避免英文版 Windows Runner (cp1252) 编码报错
env:
  PYTHONUTF8: '1'
  PYTHONIOENCODING: 'utf-8'

jobs:
  build-windows:
    runs-on: windows-latest
    timeout-minutes: 45
    env:
      NUITKA_CACHE_DIR: ${{ runner.temp }}\nuitka-cache

    steps:
      - name: 拉取代码
        uses: actions/checkout@v4

      - name: 安装 uv 与 Python 3.12
        uses: astral-sh/setup-uv@v5
        with:
          python-version: '3.12'
          enable-cache: true

      - name: 缓存 Nuitka 下载与编译结果
        uses: actions/cache@v4
        with:
          path: ${{ env.NUITKA_CACHE_DIR }}
          key: nuitka-${{ runner.os }}-${{ runner.arch }}-py3.12-${{ hashFiles('uv.lock', 'pyproject.toml', 'scripts/trim_oci.py') }}
          restore-keys: |
            nuitka-${{ runner.os }}-${{ runner.arch }}-py3.12-

      - name: 同步运行与打包依赖
        run: uv sync --group dev

      - name: 裁剪未使用的 OCI 服务模块
        run: |
          uv run --no-sync python scripts/trim_oci.py
          uv run --no-sync python -c "import oci; from app.oci_service import OciService; print('OCI trim check passed')"

      - name: 执行 Windows Nuitka 打包
        shell: pwsh
        run: |
          $mode = "${{ inputs.win_mode }}"
          if (-not $mode) { $mode = "onefile" }
          $consoleMode = if ("${{ inputs.debug_console }}" -eq "true") { "force" } else { "disable" }

          $version = "1.0.0"
          if (Test-Path "pyproject.toml") {
            $toml = Get-Content "pyproject.toml" -Raw -Encoding UTF8
            if ($toml -match '(?m)^version\s*=\s*"([^"]+)"') {
              $version = $Matches[1]
            }
          }
          $winVersion = if ($version -match '^\d+\.\d+\.\d+$') { "$version.0" } else { "1.0.0.0" }

          $nuitkaArgs = @(
            '-m', 'nuitka',
            "--mode=$mode",
            "--windows-console-mode=$consoleMode",
            '--lto=no',
            '--enable-plugin=pyside6',
            '--include-package-data=oci',
            '--assume-yes-for-downloads',
            '--output-dir=dist',
            '--output-filename=OracleA1Grabber.exe',
            '--product-name=Oracle A1 Grabber',
            "--file-version=$winVersion",
            "--product-version=$winVersion",
            '--file-description=Oracle Cloud Always Free A1 Desktop Grabber'
          )

          if ($mode -eq 'onefile') {
            $nuitkaArgs += '--remove-output'
          }

          if (Test-Path 'assets') {
            Write-Host "Include assets directory: assets"
            $nuitkaArgs += '--include-data-dir=assets=assets'
          }

          foreach ($ico in @('assets\icon.ico', 'icon.ico')) {
            if (Test-Path $ico) {
              Write-Host "Use Windows icon: $ico"
              $nuitkaArgs += "--windows-icon-from-ico=$ico"
              break
            }
          }

          $nuitkaArgs += 'main.py'

          uv run --no-sync python @nuitkaArgs
          if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

      - name: 整理 Windows 产物
        shell: pwsh
        run: |
          $mode = "${{ inputs.win_mode }}"
          if (-not $mode) { $mode = "onefile" }
          New-Item -ItemType Directory -Path release -Force | Out-Null

          if ($mode -eq "onefile") {
            Copy-Item "dist\OracleA1Grabber.exe" "release\OracleA1Grabber-windows-x64.exe"
          } else {
            Compress-Archive -Path "dist\main.dist\*" -DestinationPath "release\OracleA1Grabber-windows-x64.zip" -Force
          }

      - name: 上传 Windows 构建产物
        uses: actions/upload-artifact@v4
        with:
          name: OracleA1Grabber-windows
          path: release/*
          retention-days: 14

  build-macos:
    runs-on: macos-latest
    timeout-minutes: 45
    env:
      NUITKA_CACHE_DIR: ${{ runner.temp }}/nuitka-cache

    steps:
      - name: 拉取代码
        uses: actions/checkout@v4

      - name: 安装 uv 与 Python 3.12
        uses: astral-sh/setup-uv@v5
        with:
          python-version: '3.12'
          enable-cache: true

      - name: 缓存 Nuitka 下载与编译结果
        uses: actions/cache@v4
        with:
          path: ${{ env.NUITKA_CACHE_DIR }}
          key: nuitka-${{ runner.os }}-${{ runner.arch }}-py3.12-${{ hashFiles('uv.lock', 'pyproject.toml', 'scripts/trim_oci.py') }}
          restore-keys: |
            nuitka-${{ runner.os }}-${{ runner.arch }}-py3.12-

      - name: 同步运行与打包依赖
        run: |
          uv sync --group dev
          # 在同一虚拟环境中安装 imageio 用于 PNG -> ICNS 转换，配合 --no-sync 避免绕过 OCI 裁剪
          uv pip install imageio

      - name: 裁剪未使用的 OCI 服务模块
        run: |
          uv run --no-sync python scripts/trim_oci.py
          uv run --no-sync python -c "import oci; from app.oci_service import OciService; print('OCI trim check passed')"

      - name: 执行 macOS Nuitka 打包（.app）
        shell: bash
        run: |
          VERSION=$(uv run --no-sync python -c "import re, pathlib; m=re.search(r'(?m)^version\s*=\s*\"([^\"]+)\"', pathlib.Path('pyproject.toml').read_text(encoding='utf-8')); print(m.group(1) if m else '1.0.0')")

          NUITKA_ARGS=(
            -m nuitka
            --mode=app
            --lto=no
            --enable-plugin=pyside6
            --include-package-data=oci
            --assume-yes-for-downloads
            --remove-output
            --output-dir=dist
            --output-filename=OracleA1Grabber
            --macos-app-name="Oracle A1 Grabber"
            --macos-app-version="$VERSION"
          )

          if [ -d "assets" ]; then
            echo "Include assets directory: assets"
            NUITKA_ARGS+=(--include-data-dir=assets=assets)
          fi

          for candidate in assets/icon.icns icon.icns assets/icon.png icon.png; do
            if [ -f "$candidate" ]; then
              echo "Use macOS icon: $candidate"
              NUITKA_ARGS+=(--macos-app-icon="$candidate")
              break
            fi
          done

          uv run --no-sync python "${NUITKA_ARGS[@]}" main.py

      - name: 封装为可拖拽安装的 DMG 镜像
        shell: bash
        run: |
          APP_PATH=$(find dist -maxdepth 1 -name "*.app" | head -n 1)
          if [ -z "$APP_PATH" ]; then
            echo "No .app bundle found under dist/"
            ls -la dist
            exit 1
          fi

          rm -rf dmg_stage release
          mkdir -p dmg_stage release
          cp -R "$APP_PATH" "dmg_stage/OracleA1Grabber.app"
          ln -s /Applications "dmg_stage/Applications"

          hdiutil create \
            -volname "Oracle A1 Grabber" \
            -srcfolder dmg_stage \
            -ov -format UDZO \
            "release/OracleA1Grabber-macos-arm64.dmg"

      - name: 上传 macOS 构建产物
        uses: actions/upload-artifact@v4
        with:
          name: OracleA1Grabber-macos
          path: release/*
          retention-days: 14

  release:
    needs: [build-windows, build-macos]
    if: startsWith(github.ref, 'refs/tags/v')
    runs-on: ubuntu-latest

    steps:
      - name: 汇总双端构建产物
        uses: actions/download-artifact@v4
        with:
          path: release
          merge-multiple: true

      - name: 生成统一 SHA256 校验文件
        shell: bash
        run: |
          cd release
          sha256sum OracleA1Grabber-* > SHA256SUMS.txt
          cat SHA256SUMS.txt

      - name: 发布 GitHub Release
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          gh release create "${{ github.ref_name }}" release/* \
            --title "Oracle A1 Grabber ${{ github.ref_name }}" \
            --generate-notes
