import os
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.config import (
    APP_DIR,
    CONFIG_FILE,
    LOG_FILE,
    RESULT_FILE,
    AppConfig,
    parse_oci_config_text,
)
from app.ui.dialogs import ErrorDetailDialog, PasteConfigDialog
from app.utils import set_prevent_sleep
from app.workers import GrabWorker, PreflightWorker


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("甲骨文 A1 自动抢机助手（Always Free 桌面版）")
        self.resize(840, 680)

        self.cfg = AppConfig.load()
        self.preflight_worker: PreflightWorker | None = None
        self.grab_worker: GrabWorker | None = None
        self.last_ssh_cmd = ""

        self._build_ui()
        self._load_to_ui()

    def _build_ui(self):
        tabs = QTabWidget()
        self.setCentralWidget(tabs)

        # ---------- Tab 1: 甲骨文 API 配置 ----------
        cfg_tab = QWidget()
        cfg_layout = QVBoxLayout(cfg_tab)

        quick_bar = QHBoxLayout()
        btn_paste = QPushButton("📋 一键粘贴甲骨文配置预览（推荐小白）")
        btn_paste.setMinimumHeight(36)
        btn_paste.clicked.connect(self._on_paste_config)
        btn_import = QPushButton("📂 导入本机 ~/.oci/config")
        btn_import.setMinimumHeight(36)
        btn_import.clicked.connect(self._on_import_default_config)
        btn_open_dir = QPushButton("📁 打开配置/日志目录")
        btn_open_dir.setMinimumHeight(36)
        btn_open_dir.clicked.connect(self._on_open_app_dir)
        quick_bar.addWidget(btn_paste, 2)
        quick_bar.addWidget(btn_import, 1)
        quick_bar.addWidget(btn_open_dir, 1)
        cfg_layout.addLayout(quick_bar)

        api_group = QGroupBox("1. 甲骨文 API 密钥配置（配置仅保存在本机，不会上传到任何第三方）")
        form = QFormLayout(api_group)

        self.ed_user = QLineEdit()
        self.ed_user.setPlaceholderText("ocid1.user.oc1..xxxx")
        self.ed_fingerprint = QLineEdit()
        self.ed_fingerprint.setPlaceholderText("aa:bb:cc:dd:...")
        self.ed_tenancy = QLineEdit()
        self.ed_tenancy.setPlaceholderText("ocid1.tenancy.oc1..xxxx")
        self.ed_region = QLineEdit()
        self.ed_region.setPlaceholderText("例如 ap-tokyo-1 / us-sanjose-1 / ap-singapore-1")

        key_row = QHBoxLayout()
        self.ed_key_file = QLineEdit()
        self.ed_key_file.setPlaceholderText("选择从甲骨文控制台下载的 .pem 私钥文件")
        btn_pick_key = QPushButton("浏览...")
        btn_pick_key.clicked.connect(self._on_pick_key_file)
        key_row.addWidget(self.ed_key_file)
        key_row.addWidget(btn_pick_key)

        self.ed_passphrase = QLineEdit()
        self.ed_passphrase.setEchoMode(QLineEdit.Password)
        self.ed_passphrase.setPlaceholderText("默认留空（仅当你的私钥设置了密码时填写）")

        form.addRow("User OCID：", self.ed_user)
        form.addRow("Fingerprint：", self.ed_fingerprint)
        form.addRow("Tenancy OCID：", self.ed_tenancy)
        form.addRow("家乡区域 Region：", self.ed_region)
        form.addRow("API 私钥 (.pem)：", key_row)
        form.addRow("私钥密码 (可选)：", self.ed_passphrase)
        cfg_layout.addWidget(api_group)

        ssh_group = QGroupBox("2. 登录服务器的 SSH 密钥与推送通知（小白保持默认即可）")
        ssh_form = QFormLayout(ssh_group)

        ssh_row = QHBoxLayout()
        self.ed_ssh_priv = QLineEdit()
        btn_pick_ssh = QPushButton("修改路径...")
        btn_pick_ssh.clicked.connect(self._on_pick_ssh_path)
        ssh_row.addWidget(self.ed_ssh_priv)
        ssh_row.addWidget(btn_pick_ssh)

        notify_row = QHBoxLayout()
        self.cb_notify_type = QComboBox()
        self.cb_notify_type.addItems(["不启用", "飞书", "企业微信", "Bark", "自定义POST"])
        self.ed_notify_url = QLineEdit()
        self.ed_notify_url.setPlaceholderText("可选：填入 Webhook 地址，抢到后推送到手机")
        notify_row.addWidget(self.cb_notify_type, 1)
        notify_row.addWidget(self.ed_notify_url, 3)

        ssh_form.addRow("SSH 私钥保存路径：", ssh_row)
        ssh_form.addRow("抢到消息推送：", notify_row)
        cfg_layout.addWidget(ssh_group)

        btn_bar = QHBoxLayout()
        btn_save = QPushButton("💾 保存配置")
        btn_save.setMinimumHeight(38)
        btn_save.clicked.connect(self._on_save_config)
        self.btn_test = QPushButton("🩺 一键体检 / 测试连接")
        self.btn_test.setMinimumHeight(38)
        self.btn_test.clicked.connect(self._on_test_connection)
        btn_bar.addWidget(btn_save)
        btn_bar.addWidget(self.btn_test)
        cfg_layout.addLayout(btn_bar)
        cfg_layout.addStretch()

        # ---------- Tab 2: 抢机控制台 ----------
        run_tab = QWidget()
        run_layout = QVBoxLayout(run_tab)

        opt_group = QGroupBox("Always Free 抢机策略（已锁定永久免费安全范围）")
        opt_form = QFormLayout(opt_group)

        self.cb_strategy = QComboBox()
        self.cb_strategy.addItems(
            ["优先 2核12G，无货降级 1核6G", "仅抢 2核12G（满配）", "仅抢 1核6G"]
        )
        self.cb_os = QComboBox()
        self.cb_os.addItems(["Ubuntu 24.04 (ARM)", "Ubuntu 22.04 (ARM)", "Oracle Linux 9 (ARM)"])

        vol_row = QHBoxLayout()
        self.sp_boot_gb = QSpinBox()
        self.sp_boot_gb.setRange(50, 200)
        self.sp_boot_gb.setSuffix(" GB")
        vol_tip = QLabel("免费账户总存储上限 200 GB，建议留 50 GB 给后续免费实例")
        vol_row.addWidget(self.sp_boot_gb)
        vol_row.addWidget(vol_tip)

        name_sleep_row = QHBoxLayout()
        self.ed_display_name = QLineEdit()
        self.ed_display_name.setMaximumWidth(180)
        self.chk_prevent_sleep = QCheckBox("挂机时阻止电脑自动休眠")
        name_sleep_row.addWidget(self.ed_display_name)
        name_sleep_row.addSpacing(16)
        name_sleep_row.addWidget(self.chk_prevent_sleep)
        name_sleep_row.addStretch()

        opt_form.addRow("规格策略：", self.cb_strategy)
        opt_form.addRow("操作系统：", self.cb_os)
        opt_form.addRow("引导卷大小：", vol_row)
        opt_form.addRow("实例名称：", name_sleep_row)
        run_layout.addWidget(opt_group)

        ctrl_row = QHBoxLayout()
        self.btn_start = QPushButton("🚀 开始自动抢机")
        self.btn_start.setMinimumHeight(42)
        self.btn_start.clicked.connect(self._on_start_grab)

        self.btn_stop = QPushButton("⏹ 立即停止")
        self.btn_stop.setMinimumHeight(42)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._on_stop_grab)

        self.btn_copy_ssh = QPushButton("📋 复制 SSH 登录命令")
        self.btn_copy_ssh.setMinimumHeight(42)
        self.btn_copy_ssh.setEnabled(False)
        self.btn_copy_ssh.clicked.connect(self._on_copy_ssh)

        ctrl_row.addWidget(self.btn_start, 2)
        ctrl_row.addWidget(self.btn_stop, 1)
        ctrl_row.addWidget(self.btn_copy_ssh, 1)
        run_layout.addLayout(ctrl_row)

        self.lbl_status = QLabel()
        self.lbl_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.lbl_status.setStyleSheet("font-weight: bold; color: #1a5fb4; padding: 4px 0;")
        self._set_status("待机（建议先在「甲骨文配置」页点一次「一键体检」）")
        run_layout.addWidget(self.lbl_status)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        mono_font = "Menlo" if sys.platform == "darwin" else "Consolas"
        self.log_view.setFont(QFont(mono_font, 11 if sys.platform == "darwin" else 9))
        run_layout.addWidget(self.log_view, 1)

        # ---------- Tab 3: 小白使用步骤 ----------
        help_tab = QWidget()
        help_layout = QVBoxLayout(help_tab)
        guide = QTextEdit()
        guide.setReadOnly(True)
        guide.setHtml(
            f"""
            <h3>零基础 4 步上手指南（纯免费账号）</h3>
            <ol style="line-height: 1.8; font-size: 13px;">
              <li><b>在甲骨文控制台建好网络（仅需一次）</b><br>
                  登录 Oracle Cloud → 左上角菜单 → <b>网络 (Networking)</b> → <b>虚拟云网络 (VCN)</b>
                  → 点击「<b>启动 VCN 向导</b>」→ 选择「<b>创建具有 Internet 连接的 VCN</b>」→ 一路下一步完成即可。</li>
              <li><b>生成 API 密钥</b><br>
                  点控制台右上角头像 → <b>我的概要信息 (My Profile)</b> → 左侧 <b>API 密钥 (API Keys)</b>
                  → 点击「<b>添加 API 密钥</b>」→ 选择「生成 API 密钥对」→ <b>点击下载私有密钥（.pem 文件）</b>保存到电脑
                  → 点击「添加」，此时页面会弹出一段 <b>配置文件预览</b>，点击「复制」。</li>
              <li><b>回到本软件一键导入</b><br>
                  切到「<b>甲骨文配置</b>」页 → 点「<b>一键粘贴甲骨文配置预览</b>」粘贴确定 → 在「API 私钥」栏点「浏览」选中刚下载的 <code>.pem</code> 文件
                  → 点击「<b>一键体检 / 测试连接</b>」，提示通过即可。</li>
              <li><b>开始挂机抢机</b><br>
                  切到「<b>抢机控制台</b>」页 → 点击「<b>开始自动抢机</b>」。程序会自动轮询家乡区域的全部可用区，先抢 2核12G、无货再试 1核6G，
                  遇到限流自动退避。抢到后会自动响铃、弹窗并把公网 IP 和登录命令保存到：<code>{RESULT_FILE}</code>。</li>
            </ol>
            <p style="color: #666;">注：纯免费账号的 A1 实例若连续 7 天 CPU/内存/网络同时低于 20%，存在被官方闲置回收的风险，抢到后建议跑上实际服务。</p>
            """
        )
        help_layout.addWidget(guide)

        tabs.addTab(cfg_tab, "① 甲骨文配置")
        tabs.addTab(run_tab, "② 抢机控制台")
        tabs.addTab(help_tab, "③ 小白使用步骤")
        self.tabs = tabs

    # ---------- UI 与配置同步 ----------

    def _set_status(self, text: str):
        single_line = " ".join(text.splitlines()).strip()
        if len(single_line) > 70:
            display = single_line[:70] + "...（详情见下方日志）"
        else:
            display = single_line
        self.lbl_status.setText(f"当前状态：{display}")
        self.lbl_status.setToolTip(text)

    def _load_to_ui(self):
        self.ed_user.setText(self.cfg.user)
        self.ed_fingerprint.setText(self.cfg.fingerprint)
        self.ed_tenancy.setText(self.cfg.tenancy)
        self.ed_region.setText(self.cfg.region)
        self.ed_key_file.setText(self.cfg.key_file)
        self.ed_passphrase.setText(self.cfg.pass_phrase)
        self.ed_ssh_priv.setText(self.cfg.ssh_priv_path)
        self.ed_display_name.setText(self.cfg.display_name)
        self.cb_strategy.setCurrentText(self.cfg.shape_strategy)
        self.cb_os.setCurrentText(self.cfg.os_choice)
        self.sp_boot_gb.setValue(max(50, min(200, self.cfg.boot_volume_gb)))
        self.chk_prevent_sleep.setChecked(self.cfg.prevent_sleep)
        self.cb_notify_type.setCurrentText(self.cfg.notify_type)
        self.ed_notify_url.setText(self.cfg.notify_url)

    def _collect_from_ui(self) -> AppConfig:
        self.cfg = AppConfig(
            user=self.ed_user.text().strip(),
            fingerprint=self.ed_fingerprint.text().strip(),
            tenancy=self.ed_tenancy.text().strip(),
            region=self.ed_region.text().strip(),
            key_file=self.ed_key_file.text().strip(),
            pass_phrase=self.ed_passphrase.text().strip(),
            ssh_priv_path=self.ed_ssh_priv.text().strip(),
            display_name=self.ed_display_name.text().strip() or "a1-01",
            shape_strategy=self.cb_strategy.currentText(),
            os_choice=self.cb_os.currentText(),
            boot_volume_gb=self.sp_boot_gb.value(),
            prevent_sleep=self.chk_prevent_sleep.isChecked(),
            notify_type=self.cb_notify_type.currentText(),
            notify_url=self.ed_notify_url.text().strip(),
        )
        return self.cfg

    def _validate_basic_fields(self, cfg: AppConfig) -> str | None:
        if not cfg.user or not cfg.fingerprint or not cfg.tenancy or not cfg.region:
            return "请先填完 User、Fingerprint、Tenancy 和 Region（可直接点「一键粘贴甲骨文配置预览」）。"
        key_path = os.path.expanduser(cfg.key_file)
        if not key_path or not Path(key_path).is_file():
            return "请先选择有效的甲骨文 API 私钥（.pem 文件）。"
        return None

    def _append_log(self, message: str, level: str = "INFO"):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] [{level}] {message}"
        color_map = {
            "INFO": "#222222",
            "WARN": "#b36b00",
            "ERROR": "#c01c28",
            "SUCCESS": "#1a7f37",
        }
        color = color_map.get(level, "#222222")
        safe_html = (
            line.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br>")
        )
        self.log_view.append(f'<span style="color:{color};">{safe_html}</span>')
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    # ---------- 交互事件 ----------

    def _apply_parsed_fields(self, parsed: dict[str, str]):
        if "user" in parsed:
            self.ed_user.setText(parsed["user"])
        if "fingerprint" in parsed:
            self.ed_fingerprint.setText(parsed["fingerprint"])
        if "tenancy" in parsed:
            self.ed_tenancy.setText(parsed["tenancy"])
        if "region" in parsed:
            self.ed_region.setText(parsed["region"])
        if "key_file" in parsed:
            self.ed_key_file.setText(os.path.expanduser(parsed["key_file"]))
        if "pass_phrase" in parsed:
            self.ed_passphrase.setText(parsed["pass_phrase"])
        self._collect_from_ui().save()

    def _on_paste_config(self):
        dlg = PasteConfigDialog(self)
        if dlg.exec() == QDialog.Accepted:
            parsed = dlg.get_parsed()
            if not parsed:
                QMessageBox.warning(self, "未识别到字段", "粘贴的内容里没有找到 user / tenancy 等有效字段。")
                return
            self._apply_parsed_fields(parsed)
            QMessageBox.information(
                self,
                "解析完成",
                "已自动填入配置！请确认「API 私钥 (.pem)」路径是否正确，然后点击「一键体检」。",
            )

    def _on_import_default_config(self):
        default_path = Path.home() / ".oci" / "config"
        if not default_path.exists():
            QMessageBox.information(self, "未找到文件", f"本机不存在 {default_path}")
            return
        parsed = parse_oci_config_text(default_path.read_text(encoding="utf-8", errors="ignore"))
        if not parsed:
            QMessageBox.warning(self, "解析失败", "未能从 ~/.oci/config 中读取到 [DEFAULT] 配置。")
            return
        self._apply_parsed_fields(parsed)
        QMessageBox.information(self, "导入成功", f"已从 {default_path} 导入配置。")

    def _on_open_app_dir(self):
        APP_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(APP_DIR)))

    def _on_pick_key_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择甲骨文 API 私钥文件", str(Path.home()), "私钥文件 (*.pem *.key);;所有文件 (*.*)"
        )
        if path:
            self.ed_key_file.setText(path)

    def _on_pick_ssh_path(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "选择 SSH 私钥保存位置",
            self.ed_ssh_priv.text() or str(Path.home() / ".ssh" / "oracle-a1"),
        )
        if path:
            self.ed_ssh_priv.setText(path)

    def _on_save_config(self):
        self._collect_from_ui().save()
        QMessageBox.information(self, "已保存", f"配置已保存到：\n{CONFIG_FILE}")

    def _on_test_connection(self):
        cfg = self._collect_from_ui()
        cfg.save()
        err = self._validate_basic_fields(cfg)
        if err:
            QMessageBox.warning(self, "配置不完整", err)
            return

        self.btn_test.setEnabled(False)
        self.btn_test.setText("体检中，请稍候...")
        self.tabs.setCurrentIndex(1)

        self.preflight_worker = PreflightWorker(cfg)
        self.preflight_worker.log_signal.connect(self._append_log)
        self.preflight_worker.done_signal.connect(self._on_test_done)
        self.preflight_worker.start()

    def _on_test_done(self, ok: bool, msg: str, detail: str = ""):
        self.btn_test.setEnabled(True)
        self.btn_test.setText("🩺 一键体检 / 测试连接")
        if ok:
            QMessageBox.information(self, "体检通过", msg)
        else:
            ErrorDetailDialog("体检未通过", msg, detail, self).exec()

    def _on_start_grab(self):
        cfg = self._collect_from_ui()
        cfg.save()
        err = self._validate_basic_fields(cfg)
        if err:
            QMessageBox.warning(self, "配置不完整", err)
            self.tabs.setCurrentIndex(0)
            return

        self.btn_start.setEnabled(False)
        self.btn_test.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.btn_copy_ssh.setEnabled(False)

        self.grab_worker = GrabWorker(cfg)
        self.grab_worker.log_signal.connect(self._append_log)
        self.grab_worker.status_signal.connect(self._set_status)
        self.grab_worker.success_signal.connect(self._on_grab_success)
        self.grab_worker.stopped_signal.connect(self._on_grab_stopped)
        self.grab_worker.start()

    def _on_stop_grab(self):
        if self.grab_worker and self.grab_worker.isRunning():
            self.btn_stop.setEnabled(False)
            self._set_status("正在停止...")
            self.grab_worker.request_stop()

    def _on_grab_success(self, data: dict):
        self.last_ssh_cmd = data.get("ssh_cmd", "")
        if self.last_ssh_cmd.startswith("ssh "):
            self.btn_copy_ssh.setEnabled(True)
        self._append_log("\n" + data["summary"], "SUCCESS")
        QMessageBox.information(self, "🎉 抢机成功！", data["summary"])

    def _on_grab_stopped(self, reason: str):
        self.btn_start.setEnabled(True)
        self.btn_test.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self._set_status(reason)

    def _on_copy_ssh(self):
        if self.last_ssh_cmd:
            QApplication.clipboard().setText(self.last_ssh_cmd)
            QMessageBox.information(self, "已复制", f"已复制登录命令：\n{self.last_ssh_cmd}")

    def closeEvent(self, event):
        if self.grab_worker and self.grab_worker.isRunning():
            reply = QMessageBox.question(
                self,
                "正在抢机",
                "后台仍在自动抢机中，确定要停止并退出吗？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                event.ignore()
                return
            self.grab_worker.request_stop()
            self.grab_worker.wait(5000)
        set_prevent_sleep(False)
        event.accept()
