# Oracle A1 Grabber（甲骨文 A1 自动抢机助手）

<p align="center">
  <img src="assets/icon.png" width="96" alt="Oracle A1 Grabber Logo" />
</p>

一款面向 **Oracle Cloud 纯免费账号（Always Free）** 的跨平台桌面端 Ampere A1（`VM.Standard.A1.Flex`）自动抢机工具，基于 **Python + PySide6 + 官方 OCI SDK** 构建。

无需安装 OCI CLI、无需配置 OpenSSH、无需接触命令行，下载打包后的桌面程序即可开箱使用。

---

## 核心特性

* **零外部依赖**：内置甲骨文官方 Python SDK 与 `cryptography`，纯本地完成接口签名与 Ed25519 SSH 密钥生成。
* **小白友好配置**：支持一键粘贴甲骨文控制台弹出的 API 配置预览自动解析填表，也支持直接导入本机 `~/.oci/config`。
* **开抢前一键体检**：自动校验 API 密钥有效性、家乡区域（Home Region）、公网子网、200 GB 免费存储余量以及是否已存在 A1 实例。
* **纯免费额度护栏**：界面严格锁定 Always Free 安全范围（`2核12G → 1核6G`，引导卷 `50~200 GB`），防止误创付费配置。
* **稳健抢机策略**：
  * 先遍历全部可用区尝试高配，无货再按可用区降级兜底
  * 自动按可用区匹配区域子网或单 AD 公网子网
  * 内置随机抖动间隔与 `429 TooManyRequests` 指数退避
  * 网络超时或触发额度上限后自动复查「幽灵实例」，避免重复申请
  * 认证/参数/权限等不可重试错误自动熔断停机
* **无人值守体验**：支持 Windows / macOS 防休眠、随时秒停、声音与弹窗提醒、一键复制 SSH 登录命令，以及飞书 / 企业微信 / Bark / 自定义 Webhook 推送。

---

## 普通用户快速上手

### 1. 下载程序

前往本仓库右侧的 **[Releases](../../releases)** 页面下载对应系统的安装包：

* **Windows（x64）**：下载 `OracleA1Grabber-windows-x64.exe`，双击直接运行。
* **macOS（Apple Silicon）**：下载 `OracleA1Grabber-macos-arm64.dmg`，拖入「应用程序」文件夹。
  > 首次打开未公证的 macOS 应用时，若系统提示「已损坏」或「无法验证开发者」，在终端执行以下命令放行即可：
  > ```bash
  > xattr -cr /Applications/OracleA1Grabber.app
  > ```

### 2. 四步开始抢机

1. **创建公网 VCN（仅需一次）**  
   登录 Oracle Cloud 控制台 → 左上角菜单 → **网络 (Networking)** → **虚拟云网络 (VCN)** → 点击 **启动 VCN 向导** → 选择 **创建具有 Internet 连接的 VCN** → 一路下一步完成。
2. **生成 API 密钥**  
   点击右上角头像 → **我的概要信息 (My Profile)** → 左侧 **API 密钥 (API Keys)** → 点击 **添加 API 密钥** → 选择 **生成 API 密钥对** → **下载私有密钥（`.pem` 文件）** → 点击 **添加**，复制弹出的整段 **配置文件预览**。
3. **导入配置并体检**  
   打开软件，在 **① 甲骨文配置** 页点击 **一键粘贴甲骨文配置预览** → 浏览选中刚下载的 `.pem` 私钥 → 点击 **一键体检 / 测试连接**，确认体检通过。
4. **挂机抢机**  
   切换到 **② 抢机控制台** → 选择规格策略与系统镜像 → 点击 **开始自动抢机**。抢到后会自动响铃、弹窗并保存登录信息。

### 3. 本地数据存放位置

程序所有配置、日志与抢机结果均仅保存在本地，不会上传到任何第三方服务器：

* **Windows**：与 `.exe` 位于同一目录下（`config.json`、`oracle-a1-grab.log`、`oracle-a1-result.txt`）
* **macOS**：`~/Library/Application Support/OracleA1Grabber/`（可在软件内点击「打开配置/日志目录」直达）

---

## 开发者指南

### 项目结构

```text
.
├── main.py                       # 程序启动入口（任务栏图标、AppUserModelID、启动主窗口）
├── pyproject.toml                # 项目依赖与 Nuitka 开发依赖声明
├── build.ps1                     # Windows 本地一键 Nuitka 打包脚本
├── assets/
│   ├── icon.png                  # 应用图标（macOS / 窗口）
│   └── icon.ico                  # 多分辨率图标（Windows .exe / 任务栏）
├── app/
│   ├── config.py                 # 跨平台目录定位、AppConfig 数据模型与配置解析
│   ├── utils.py                  # 防休眠、提示音、SSH 密钥生成、Webhook 与异常格式化
│   ├── oci_service.py            # 纯 OCI SDK 业务逻辑（体检、查重、创建实例、取公网 IP）
│   ├── workers.py                # 后台线程（体检线程、抢机循环与状态轮询）
│   └── ui/
│       ├── dialogs.py            # 独立弹窗（粘贴配置、固定尺寸可滚动报错详情）
│       └── main_window.py        # 主窗口界面与事件绑定
└── .github/workflows/build.yml   # GitHub Actions 双端自动编译与发版工作流
```

### 本地源码运行

要求 **Python 3.11+** 及 [uv](https://docs.astral.sh/uv/)：

```bash
uv sync
uv run python main.py
```

### Windows 本地打包（Nuitka）

```powershell
# 导出单个独立 exe 到 dist\OracleA1Grabber.exe（默认隐藏黑框）
.\build.ps1

# 保留控制台窗口，方便排查运行报错
.\build.ps1 -DebugConsole

# 导出文件夹版本（启动更快，方便调试资源文件）
.\build.ps1 -Mode standalone
```

### GitHub Actions 云端双端打包

工作流文件位于 `.github/workflows/build.yml`，同时支持以下两种方式构建 Windows 与 macOS 安装包：

* **自动发版**：推送 `v*` 格式标签（如 `git tag v1.0.0 && git push origin v1.0.0`），自动编译双端并创建 GitHub Release 与 `SHA256SUMS.txt`。
* **手动构建**：进入仓库 **Actions** → **Build Desktop App (Windows & macOS)** → 点击 **Run workflow**，编译完成后在 Artifacts 下载产物。

---

## 注意事项

* **Always Free 免费额度说明**：当前纯免费账号的 Ampere A1 永久免费计算额度为 **2 核 12 GB 内存**（每月 1,500 OCPU 小时 / 9,000 GB 小时），总块存储/引导卷免费上限为 **200 GB**，且仅限在账号的 **家乡区域（Home Region）** 创建。部分特定区域（如韩国春川 `ap-chuncheon-1`）受官方限制无法创建免费 A1。
* **闲置回收机制**：纯免费账号的实例若在连续 7 天内 CPU（95 百分位）、网络与内存使用率同时低于 20%，存在被 Oracle 判定闲置并停机回收的风险，抢到后建议部署实际业务。
* **密钥安全**：切勿将本地生成的 `config.json`、`.pem` API 私钥、`oracle-a1` SSH 私钥或 `oracle-a1-result.txt` 上传至公开代码仓库（`.gitignore` 已默认屏蔽上述文件）。

---

## 免责声明与开源协议

本项目仅供学习与个人自动化管理 Oracle Cloud 资源使用，请遵守 Oracle Cloud 服务条款，合理控制请求频率。  
基于 [MIT License](LICENSE) 开源。
