import ctypes
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.config import get_app_dir, get_resource_dir
from app.ui.main_window import MainWindow


def load_app_icon() -> QIcon:
    """加载应用图标：优先从打包资源目录读取，兼容 Windows 多分辨率 .ico 与 macOS .png"""
    candidates = ["icon.ico", "icon.png"] if sys.platform == "win32" else ["icon.png", "icon.ico"]
    search_dirs = [get_resource_dir() / "assets", get_app_dir() / "assets"]
    for base in search_dirs:
        for name in candidates:
            p = base / name
            if p.is_file():
                return QIcon(str(p))
    return QIcon()


def main():
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "oracle.a1.grabber.desktop.1"
            )
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    app_icon = load_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    win = MainWindow()
    if not app_icon.isNull():
        win.setWindowIcon(app_icon)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
