import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


def get_app_dir() -> Path:
    """用户可写数据目录（存放 config.json、日志和抢机结果）"""
    if sys.platform == "darwin":
        app_dir = Path.home() / "Library" / "Application Support" / "OracleA1Grabber"
        app_dir.mkdir(parents=True, exist_ok=True)
        return app_dir

    compiled = globals().get("__compiled__")
    if compiled is not None and hasattr(compiled, "containing_dir"):
        return Path(compiled.containing_dir).resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.argv[0]).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_resource_dir() -> Path:
    """只读资源目录（源码模式与 Nuitka 打包后均指向 assets 所在根目录）"""
    return Path(__file__).resolve().parent.parent


APP_DIR = get_app_dir()
CONFIG_FILE = APP_DIR / "config.json"
LOG_FILE = APP_DIR / "oracle-a1-grab.log"
RESULT_FILE = APP_DIR / "oracle-a1-result.txt"


def parse_oci_config_text(raw_text: str) -> dict[str, str]:
    """解析甲骨文控制台复制的配置预览或 ~/.oci/config 的 [DEFAULT] 区块"""
    result: dict[str, str] = {}
    has_section_header = bool(re.search(r"^\s*\[.+\]\s*$", raw_text, re.MULTILINE))
    in_default = not has_section_header

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        sec_match = re.match(r"^\[(.+)\]$", line)
        if sec_match:
            in_default = sec_match.group(1).strip().upper() == "DEFAULT"
            continue
        if not in_default or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip().lower()
        v = v.strip().strip('"').strip("'")
        if k in {"user", "fingerprint", "tenancy", "region", "key_file", "pass_phrase"}:
            if k == "key_file" and ("<" in v or ">" in v):
                continue
            result[k] = v
    return result


@dataclass
class AppConfig:
    user: str = ""
    fingerprint: str = ""
    tenancy: str = ""
    region: str = ""
    key_file: str = ""
    pass_phrase: str = ""
    ssh_priv_path: str = str(Path.home() / ".ssh" / "oracle-a1")
    display_name: str = "a1-01"
    shape_strategy: str = "优先 2核12G，无货降级 1核6G"
    os_choice: str = "Ubuntu 24.04 (ARM)"
    boot_volume_gb: int = 50
    prevent_sleep: bool = True
    notify_type: str = "不启用"
    notify_url: str = ""

    @classmethod
    def load(cls) -> "AppConfig":
        if CONFIG_FILE.exists():
            try:
                raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
                return cls(**{k: v for k, v in raw.items() if k in valid_keys})
            except Exception:
                pass
        return cls()

    def save(self) -> None:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def to_oci_dict(self) -> dict[str, str]:
        cfg = {
            "user": self.user.strip(),
            "fingerprint": self.fingerprint.strip(),
            "tenancy": self.tenancy.strip(),
            "region": self.region.strip(),
            "key_file": os.path.expanduser(self.key_file.strip()),
        }
        if self.pass_phrase.strip():
            cfg["pass_phrase"] = self.pass_phrase.strip()
        return cfg

    def get_shape_queue(self) -> list[tuple[str, float, float]]:
        if self.shape_strategy == "仅抢 2核12G（满配）":
            return [("2核12G", 2.0, 12.0)]
        if self.shape_strategy == "仅抢 1核6G":
            return [("1核6G", 1.0, 6.0)]
        return [("2核12G", 2.0, 12.0), ("1核6G", 1.0, 6.0)]

    def get_os_filter(self) -> tuple[str, str]:
        mapping = {
            "Ubuntu 24.04 (ARM)": ("Canonical Ubuntu", "24.04"),
            "Ubuntu 22.04 (ARM)": ("Canonical Ubuntu", "22.04"),
            "Oracle Linux 9 (ARM)": ("Oracle Linux", "9"),
        }
        return mapping.get(self.os_choice, ("Canonical Ubuntu", "24.04"))
