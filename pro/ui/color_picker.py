"""调色盘对话框：选槽位 → 选颜色（色板 / HEX / 系统取色）→ 实时预览整套配色。"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import t, translate_qt_tree
from .theme import (
    CUSTOM_DEFAULTS,
    CUSTOM_OPTIONAL,
    CUSTOM_SLOT_LABELS,
    build_custom_palette,
    normalize_hex,
)

# 色板：一行暖色、一行冷色、一行中性色，点一下直接套到当前槽位
SWATCH_GRID: tuple[tuple[str, ...], ...] = (
    ("#e5484d", "#e8733a", "#f2b134", "#e8c547", "#8bbf4a", "#3fa66b"),
    ("#2ea8a0", "#2f9fd0", "#3f7fe0", "#5b6ee1", "#8b5cf6", "#c25bc9"),
    ("#1f2937", "#0f1418", "#151c22", "#243039", "#5f6d79", "#8b9aa7"),
    ("#e6edf3", "#f3efe4", "#fdf2f5", "#eef5fb", "#fbe6ec", "#ffffff"),
)
CUSTOM_SLOTS: tuple[str, ...] = ("bg", "panel", "text", "accent") + tuple(CUSTOM_OPTIONAL)


class ColorPickerDialog(QDialog):
    """整套配色一起调：左侧槽位 + 色板 + HEX，右侧实时预览。"""

    colors_changed = Signal(dict)

    def __init__(self, parent=None, colors: dict[str, str] | None = None):
        super().__init__(parent)
        self.setWindowTitle("调色盘 · 自定义配色")
        self.resize(720, 540)
        incoming = colors or {}
        self._colors: dict[str, str] = {}
        for key, fallback in CUSTOM_DEFAULTS.items():
            raw = incoming.get(key) if key in incoming else None
            value = normalize_hex(str(raw), fallback) if raw else fallback
            self._colors[key] = value
        for key in CUSTOM_OPTIONAL:
            raw = (colors or {}).get(key)
            if raw:
                value = normalize_hex(str(raw), "")
                if value:
                    self._colors[key] = value
        self._slot = "accent"
        self._build()
        self._sync_controls()

    # ---- UI ----
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        body = QHBoxLayout()
        body.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(8)

        row = QHBoxLayout()
        row.addWidget(QLabel("正在调整"))
        self.slot_combo = QComboBox()
        for key in CUSTOM_SLOTS:
            self.slot_combo.addItem(t(CUSTOM_SLOT_LABELS[key]), key)
        self.slot_combo.currentIndexChanged.connect(self._slot_changed)
        row.addWidget(self.slot_combo, 1)
        left.addLayout(row)

        self.slot_hint = QLabel("")
        self.slot_hint.setObjectName("Faint")
        self.slot_hint.setWordWrap(True)
        left.addWidget(self.slot_hint)

        swatch_title = QLabel("色板（点一下套用到当前槽位）")
        swatch_title.setObjectName("Muted")
        left.addWidget(swatch_title)
        grid = QGridLayout()
        grid.setSpacing(6)
        self._swatches: list[QPushButton] = []
        for r, colors in enumerate(SWATCH_GRID):
            for c, value in enumerate(colors):
                button = QPushButton("")
                button.setFixedSize(34, 28)
                button.setCursor(Qt.PointingHandCursor)
                button.setToolTip(value)
                button.setStyleSheet(
                    f"QPushButton {{ background:{value}; border:1px solid #00000055; border-radius:5px; }}"
                    f"QPushButton:hover {{ border:2px solid #ffffffaa; }}"
                )
                button.clicked.connect(lambda _=False, v=value: self.set_slot_color(v))
                grid.addWidget(button, r, c)
                self._swatches.append(button)
        left.addLayout(grid)

        hex_row = QHBoxLayout()
        hex_row.addWidget(QLabel("HEX"))
        self.hex_edit = QLineEdit()
        self.hex_edit.setPlaceholderText("#rrggbb 或 rrggbb")
        self.hex_edit.setMaxLength(7)
        self.hex_edit.editingFinished.connect(self._hex_committed)
        hex_row.addWidget(self.hex_edit, 1)
        pick = QPushButton("系统取色…")
        pick.clicked.connect(self._pick_from_system)
        hex_row.addWidget(pick)
        left.addLayout(hex_row)
        left.addStretch(1)

        right = QVBoxLayout()
        right.setSpacing(8)
        preview_title = QLabel("实时预览")
        preview_title.setObjectName("Muted")
        right.addWidget(preview_title)
        self.preview = QFrame()
        self.preview.setObjectName("ColorPreview")
        self.preview.setMinimumWidth(300)
        right.addWidget(self.preview, 1)
        body.addLayout(left, 1)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        self.preview_box = QLabel("")
        self.preview_box.setWordWrap(True)
        self.preview_box.setTextFormat(Qt.RichText)
        self.preview_box.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        pv = QVBoxLayout(self.preview)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.addWidget(self.preview_box)

        bottom = QHBoxLayout()
        reset = QPushButton("恢复默认配色")
        reset.clicked.connect(self._reset)
        bottom.addWidget(reset)
        bottom.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bottom.addWidget(buttons)
        root.addLayout(bottom)
        translate_qt_tree(self)

    # ---- state ----
    def colors(self) -> dict[str, str]:
        return dict(self._colors)

    def set_slot_color(self, value: Any) -> bool:
        text = normalize_hex(str(value or ""), "")
        if not text:
            return False
        self._colors[self._slot] = text
        self._sync_controls()
        self.colors_changed.emit(self.colors())
        return True

    def _slot_changed(self, _index: int) -> None:
        self._slot = str(self.slot_combo.currentData() or "accent")
        self._sync_controls()

    def _hex_committed(self) -> None:
        raw = self.hex_edit.text().strip()
        if not raw.startswith("#"):
            raw = "#" + raw
        if not self.set_slot_color(raw):
            self._sync_controls()

    def _pick_from_system(self) -> None:
        current = QColor(
            self._colors.get(self._slot)
            or build_custom_palette(self._colors).get(self._slot, "#000000")
        )
        chosen = QColorDialog.getColor(current, self, "调色盘 · 选择颜色")
        if chosen.isValid():
            self.set_slot_color(chosen.name())

    def _reset(self) -> None:
        self._colors = {key: CUSTOM_DEFAULTS[key] for key in CUSTOM_DEFAULTS}
        for key in CUSTOM_OPTIONAL:
            self._colors.pop(key, None)
        self._sync_controls()
        self.colors_changed.emit(self.colors())

    def _sync_controls(self) -> None:
        index = self.slot_combo.findData(self._slot)
        if index >= 0 and index != self.slot_combo.currentIndex():
            self.slot_combo.blockSignals(True)
            self.slot_combo.setCurrentIndex(index)
            self.slot_combo.blockSignals(False)
        self.slot_hint.setText(t(CUSTOM_SLOT_HINTS.get(self._slot, "")))
        p_current = build_custom_palette(self._colors)
        current = self._colors.get(self._slot) or p_current.get(self._slot, "")
        self.hex_edit.blockSignals(True)
        self.hex_edit.setText(current)
        self.hex_edit.blockSignals(False)
        # 当前槽位的色块加上一圈高亮
        for button in self._swatches:
            value = button.toolTip().lower()
            if value == current.lower():
                button.setStyleSheet(
                    f"QPushButton {{ background:{value}; border:2px solid {build_custom_palette(self._colors)['text']}; border-radius:5px; }}"
                )
            else:
                button.setStyleSheet(
                    f"QPushButton {{ background:{value}; border:1px solid #00000055; border-radius:5px; }}"
                    f"QPushButton:hover {{ border:2px solid #ffffffaa; }}"
                )
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        p = build_custom_palette(self._colors)
        chips = "".join(
            f"<span style='background:{self._colors.get(key) or p[key]};'>&nbsp;&nbsp;&nbsp;</span> "
            f"<span style='color:{p['muted']}; font-size:11px;'>{t(CUSTOM_SLOT_LABELS[key])}</span>&nbsp;&nbsp;"
            for key in CUSTOM_SLOTS
        )
        self.preview_box.setText(
            f"<div style='background:{p['bg']}; padding:14px; border-radius:8px;'>"
            f"<div style='color:{p['text']}; font-size:15px; font-weight:600;'>Agent Next Pro</div>"
            f"<div style='color:{p['muted']}; font-size:11px; margin-bottom:8px;'>调色盘实时预览 · 保存后生效</div>"
            f"<div style='background:{p['panel']}; border-left:3px solid {p['user']}; padding:8px 10px; margin:6px 0;'>"
            f"<span style='color:{p['user']}; font-weight:600;'>你</span>"
            f"<div style='color:{p['text']};'>帮我写一个 PowerShell 脚本</div></div>"
            f"<div style='background:{p['panel']}; border-left:3px solid {p['ai']}; padding:8px 10px; margin:6px 0;'>"
            f"<span style='color:{p['ai']}; font-weight:600;'>Agent Next</span>"
            f"<div style='color:{p['text']};'>好的，<span style='color:{p['accent']}; font-weight:600;'>已写入工作区</span>。</div>"
            f"<div style='background:{p['code_bg']}; color:{p['code_text']}; padding:5px 7px; margin-top:5px; font-family:Consolas;'>Get-ChildItem -Recurse</div></div>"
            f"<div style='margin-top:8px;'>"
            f"<span style='background:{p['accent']}; color:{p['on_accent']}; padding:5px 12px; border-radius:5px; font-weight:600;'>发送</span>"
            f"&nbsp;&nbsp;<span style='background:{p['panel2']}; color:{p['text']}; padding:5px 10px; border:1px solid {p['border']}; border-radius:5px;'>取消</span>"
            f"&nbsp;&nbsp;<span style='color:{p['danger']};'>删除</span></div>"
            f"<div style='margin-top:10px; color:{p['faint']}; font-size:11px;'>{chips}</div>"
            f"</div>"
        )


# 槽位说明（放在文件末尾避免和导入顺序纠缠）
CUSTOM_SLOT_HINTS = {
    "bg": "整个窗口的底色",
    "panel": "侧栏、消息气泡和输入框的底色",
    "text": "正文文字颜色",
    "accent": "主按钮、选中项和强调文字",
    "user": "你发出的消息旁的竖条颜色",
    "ai": "模型回复旁的竖条颜色",
    "danger": "删除、报错等警示色",
    "code_bg": "代码块/工具参数区的底色",
}
