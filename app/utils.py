import ctypes
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import oci
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

_MAC_CAFFEINATE_PROC: subprocess.Popen | None = None


def set_prevent_sleep(enable: bool) -> None:
    """挂机期间阻止 Windows / macOS 自动休眠"""
    global _MAC_CAFFEINATE_PROC

    if sys.platform == "win32":
        try:
            ES_CONTINUOUS = 0x80000000
            ES_SYSTEM_REQUIRED = 0x00000001
            flags = (ES_CONTINUOUS | ES_SYSTEM_REQUIRED) if enable else ES_CONTINUOUS
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
        except Exception:
            pass
    elif sys.platform == "darwin":
        if enable:
            if _MAC_CAFFEINATE_PROC is None or _MAC_CAFFEINATE_PROC.poll() is not None:
                try:
                    _MAC_CAFFEINATE_PROC = subprocess.Popen(
                        ["caffeinate", "-i", "-w", str(os.getpid())],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                except Exception:
                    _MAC_CAFFEINATE_PROC = None
        else:
            if _MAC_CAFFEINATE_PROC is not None:
                try:
                    _MAC_CAFFEINATE_PROC.terminate()
                except Exception:
                    pass
                _MAC_CAFFEINATE_PROC = None


def play_success_beep() -> None:
    if sys.platform == "win32":
        try:
            import winsound

            winsound.Beep(1000, 350)
            winsound.Beep(1300, 450)
            return
        except Exception:
            pass
    try:
        from PySide6.QtWidgets import QApplication

        QApplication.beep()
    except Exception:
        pass


def ensure_ssh_keypair(priv_path: Path) -> str:
    """纯 Python 生成 Ed25519 OpenSSH 密钥对，不依赖外部 ssh-keygen"""
    pub_path = Path(f"{priv_path}.pub")
    if priv_path.exists() and pub_path.exists():
        if os.name != "nt":
            try:
                os.chmod(priv_path, 0o600)
            except Exception:
                pass
        return pub_path.read_text(encoding="utf-8").strip()

    priv_path.parent.mkdir(parents=True, exist_ok=True)
    private_key = ed25519.Ed25519PrivateKey.generate()
    priv_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.OpenSSH,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.OpenSSH,
        format=serialization.PublicFormat.OpenSSH,
    )
    priv_path.write_bytes(priv_bytes)
    if os.name != "nt":
        try:
            os.chmod(priv_path, 0o600)
        except Exception:
            pass

    pub_text = pub_bytes.decode("utf-8").strip() + " oracle-a1-grabber"
    pub_path.write_text(pub_text + "\n", encoding="utf-8")
    return pub_text


def send_webhook(notify_type: str, url: str, title: str, content: str) -> tuple[bool, str]:
    """可选抢到推送通知"""
    url = url.strip()
    if notify_type == "不启用" or not url:
        return True, "未启用通知"
    try:
        if notify_type == "Bark":
            base = url.rstrip("/")
            target = f"{base}/{urllib.parse.quote(title)}/{urllib.parse.quote(content)}"
            req = urllib.request.Request(target, method="GET")
        else:
            if notify_type == "飞书":
                payload = {"msg_type": "text", "content": {"text": f"{title}\n{content}"}}
            elif notify_type == "企业微信":
                payload = {"msgtype": "text", "text": {"content": f"{title}\n{content}"}}
            else:
                payload = {"title": title, "message": content}
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                url, data=data, headers={"Content-Type": "application/json"}, method="POST"
            )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return True, f"推送成功（HTTP {resp.status}）"
    except Exception as e:
        return False, f"推送失败：{e}"


def format_error(err: Exception) -> tuple[str, str]:
    """将异常拆分为 (简短可读报错, 完整原始详情)，防止超长报错撑爆窗体"""
    detail = str(err)
    if isinstance(err, oci.exceptions.ServiceError):
        short = f"甲骨文接口报错 [{err.status} {err.code}]：\n{err.message or '请查看下方详细信息'}"
        return short, detail
    first_line = detail.splitlines()[0] if detail else repr(err)
    if len(first_line) > 160:
        first_line = first_line[:160] + "..."
    return first_line, detail
