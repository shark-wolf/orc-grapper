from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from app.config import parse_oci_config_text


class PasteConfigDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("一键粘贴甲骨文配置预览")
        self.resize(540, 320)

        layout = QVBoxLayout(self)
        tip = QLabel(
            "请直接粘贴在甲骨文控制台「添加 API 密钥」后弹出的整段配置预览：\n"
            "（例如包含 [DEFAULT]、user=...、fingerprint=...、tenancy=...、region=...）"
        )
        tip.setWordWrap(True)
        layout.addWidget(tip)

        self.editor = QTextEdit()
        self.editor.setPlaceholderText(
            "[DEFAULT]\n"
            "user=ocid1.user.oc1..xxxx\n"
            "fingerprint=aa:bb:cc:...\n"
            "tenancy=ocid1.tenancy.oc1..xxxx\n"
            "region=ap-tokyo-1\n"
            "key_file=<path to your private keyfile>"
        )
        layout.addWidget(self.editor)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("自动解析填入")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_parsed(self) -> dict[str, str]:
        return parse_oci_config_text(self.editor.toPlainText())


class ErrorDetailDialog(QDialog):
    """固定尺寸的可滚动报错弹窗，防止超长异常文本把弹窗拉出屏幕"""

    def __init__(self, title: str, short_msg: str, detail: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(520, 320)

        layout = QVBoxLayout(self)

        lbl = QLabel(short_msg)
        lbl.setWordWrap(True)
        lbl.setStyleSheet("color: #c01c28; font-weight: bold;")
        layout.addWidget(lbl)

        if detail:
            box = QTextEdit()
            box.setReadOnly(True)
            box.setPlainText(detail)
            layout.addWidget(box, 1)

        btn_row = QHBoxLayout()
        if detail:
            btn_copy = QPushButton("复制完整报错")
            btn_copy.clicked.connect(
                lambda: QApplication.clipboard().setText(f"{short_msg}\n\n{detail}")
            )
            btn_row.addWidget(btn_copy)
        btn_row.addStretch()

        btns = QDialogButtonBox(QDialogButtonBox.Ok)
        btns.button(QDialogButtonBox.Ok).setText("我知道了")
        btns.accepted.connect(self.accept)
        btn_row.addWidget(btns)
        layout.addLayout(btn_row)
