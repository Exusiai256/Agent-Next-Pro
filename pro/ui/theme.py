"""Pro 版配色和 QSS

Qt 走样式表，和 Flash 的 Tk 颜色常量是两套实现
"""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

PALETTES = {
    "dark": {
        "bg": "#0f1418",
        "panel": "#151c22",
        "panel2": "#1b242c",
        "panel3": "#243039",
        "border": "#2b3842",
        "text": "#e6edf3",
        "muted": "#8b9aa7",
        "faint": "#5f6d79",
        "accent": "#3fb6a8",
        "accent_hover": "#58cbbb",
        "danger": "#ef7b72",
        "user": "#7cc4ff",
        "ai": "#6fe0c0",
        "code_bg": "#0b1014",
        "code_text": "#d4e2ec",
        "selection": "#244450",
        "quote": "#9aa8b4",
        "error_bg": "#3a2222",
        "error_text": "#ffb4ab",
        "search": "#8a5a26",
    },
    "light": {
        "bg": "#f4f6f8",
        "panel": "#e9eef3",
        "panel2": "#dfe6ec",
        "panel3": "#d2dce4",
        "border": "#c2ced8",
        "text": "#17212a",
        "muted": "#5e6c78",
        "faint": "#8a97a2",
        "accent": "#0f8f82",
        "accent_hover": "#13a394",
        "danger": "#b3261e",
        "user": "#155e9c",
        "ai": "#276c57",
        "code_bg": "#eaf0f4",
        "code_text": "#26343f",
        "selection": "#c8dce8",
        "quote": "#5e6c78",
        "error_bg": "#f4dcd9",
        "error_text": "#8f2b22",
        "search": "#e0b26a",
    },
    "classic": {
        "bg": "#f3efe4",
        "panel": "#eae3d2",
        "panel2": "#e1d8c3",
        "panel3": "#d5c9ae",
        "border": "#c2b493",
        "text": "#2b2620",
        "muted": "#6b6253",
        "faint": "#938873",
        "accent": "#2f5d8a",
        "accent_hover": "#3b6fa3",
        "danger": "#a8322a",
        "user": "#2f5d8a",
        "ai": "#3d6b45",
        "code_bg": "#ece5d3",
        "code_text": "#332d24",
        "selection": "#c9d7e3",
        "quote": "#6b6253",
        "error_bg": "#f0d9d2",
        "error_text": "#8a2a22",
        "search": "#e3c27a",
    },
    "pink": {
        "bg": "#fdf2f5",
        "panel": "#fbe6ec",
        "panel2": "#f6d8e1",
        "panel3": "#eec6d3",
        "border": "#e2b3c3",
        "text": "#3d2430",
        "muted": "#8a5f70",
        "faint": "#b38b9a",
        "accent": "#c2547c",
        "accent_hover": "#d4668d",
        "danger": "#b3261e",
        "user": "#a84268",
        "ai": "#8c4f6b",
        "code_bg": "#f9e2e9",
        "code_text": "#4a2a37",
        "selection": "#f2c3d3",
        "quote": "#8a5f70",
        "error_bg": "#f8d7d7",
        "error_text": "#8f2b22",
        "search": "#f0c989",
    },
    "sky": {
        "bg": "#eef5fb",
        "panel": "#e2eef8",
        "panel2": "#d6e6f4",
        "panel3": "#c6dbee",
        "border": "#b0cbe3",
        "text": "#1b2c3d",
        "muted": "#54708a",
        "faint": "#839db5",
        "accent": "#2f7fc4",
        "accent_hover": "#4795d6",
        "danger": "#b3261e",
        "user": "#1f5f9c",
        "ai": "#236b8e",
        "code_bg": "#e4eff9",
        "code_text": "#22384d",
        "selection": "#bfd9f0",
        "quote": "#54708a",
        "error_bg": "#f6dcdb",
        "error_text": "#8f2b22",
        "search": "#f2d08a",
    },
}

# 界面上显示的名字；"custom" 的配色由用户用调色盘挑
THEME_LABELS: list[tuple[str, str]] = [
    ("dark", "深色（默认）"),
    ("classic", "经典"),
    ("pink", "粉色"),
    ("sky", "浅蓝"),
    ("light", "浅色"),
    ("custom", "自定义配色"),
]

CUSTOM_DEFAULTS = {
    "bg": "#fdf2f5",
    "panel": "#fbe6ec",
    "text": "#3d2430",
    "accent": "#c2547c",
}
# 调色盘里可选的高级槽位：不选就按主色自动推导；选了就覆盖对应颜色
CUSTOM_OPTIONAL = ("user", "ai", "danger", "code_bg")
CUSTOM_SLOT_LABELS = {
    "bg": "背景色",
    "panel": "面板色",
    "text": "文字色",
    "accent": "强调色",
    "user": "用户消息竖条",
    "ai": "模型消息竖条",
    "danger": "警示色",
    "code_bg": "代码块底色",
}


def _rgb(hex_color: str) -> tuple[int, int, int]:
    value = str(hex_color or "").strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        return (0, 0, 0)
    try:
        return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))
    except ValueError:
        return (0, 0, 0)


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{max(0, min(255, int(round(c)))):02x}" for c in rgb)


def _luminance(hex_color: str) -> float:
    r, g, b = _rgb(hex_color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def _mix(first: str, second: str, amount: float) -> str:
    a, b = _rgb(first), _rgb(second)
    return _hex(tuple(a[i] + (b[i] - a[i]) * amount for i in range(3)))


def _normalize_hex(value: str, fallback: str) -> str:
    text = str(value or "").strip()
    if len(text) == 7 and text.startswith("#"):
        try:
            int(text[1:], 16)
            return text.lower()
        except ValueError:
            pass
    return fallback


def normalize_hex(value: str, fallback: str = "") -> str:
    """把 #rrggbb / rrggbb / #rgb 归一成小写 #rrggbb；认不出来返回 fallback。"""
    text = str(value or "").strip()
    if len(text) == 3 and not text.startswith("#"):
        text = "#" + text
    if len(text) == 4 and text.startswith("#"):
        text = "#" + "".join(ch * 2 for ch in text[1:])
    if len(text) == 6 and not text.startswith("#"):
        text = "#" + text
    return _normalize_hex(text, fallback)


def _on_accent(accent: str) -> str:
    # 亮色强调色上用深字，深色强调色上用白字，保证主按钮看得清
    return "#06110f" if _luminance(accent) > 0.55 else "#ffffff"


def build_custom_palette(colors: dict[str, str] | None = None) -> dict[str, str]:
    """用调色盘挑的少量颜色（背景/面板/文字/强调色）推导出完整配色。"""
    chosen = dict(CUSTOM_DEFAULTS)
    for key, fallback in CUSTOM_DEFAULTS.items():
        if isinstance(colors, dict) and colors.get(key):
            chosen[key] = _normalize_hex(str(colors[key]), fallback)
    bg, panel, text, accent = chosen["bg"], chosen["panel"], chosen["text"], chosen["accent"]
    dark = _luminance(bg) < 0.45
    # 亮色主题里往黑色混；深色主题里往白色混
    toward = "#ffffff" if dark else "#000000"
    result = {
        "bg": bg,
        "panel": panel,
        "panel2": _mix(panel, toward, 0.05),
        "panel3": _mix(panel, toward, 0.11),
        "border": _mix(panel, toward, 0.20),
        "text": text,
        "muted": _mix(text, bg, 0.35),
        "faint": _mix(text, bg, 0.52),
        "accent": accent,
        "accent_hover": _mix(accent, toward, 0.15),
        "danger": "#ef7b72" if dark else "#b3261e",
        "user": _mix(accent, text, 0.25),
        "ai": _mix(accent, text, 0.45),
        "code_bg": _mix(bg, toward, 0.05),
        "code_text": _mix(text, bg, 0.08),
        "selection": _mix(bg, accent, 0.38),
        "quote": _mix(text, bg, 0.30),
        "error_bg": "#3a2222" if dark else "#f4dcd9",
        "error_text": "#ffb4ab" if dark else "#8f2b22",
        "search": _mix(accent, bg, 0.55),
        "on_accent": _on_accent(accent),
    }
    # 高级槽位：调色盘里明确挑过的才覆盖，否则保持自动推导
    for key in CUSTOM_OPTIONAL:
        raw = colors.get(key) if isinstance(colors, dict) else None
        if raw:
            chosen_value = _normalize_hex(str(raw), "")
            if chosen_value:
                result[key] = chosen_value
    return result


for _palette in list(PALETTES.values()):
    _palette["on_accent"] = _on_accent(_palette["accent"])


def palette(name: str, custom: dict[str, str] | None = None) -> dict[str, str]:
    if name == "custom":
        result = build_custom_palette(custom)
        return result
    return PALETTES.get(name, PALETTES["dark"])


def stylesheet(name: str, custom: dict[str, str] | None = None) -> str:
    p = palette(name, custom)
    return f"""
    QWidget {{
        background: {p['bg']};
        color: {p['text']};
    }}
    QMainWindow, QDialog {{ background: {p['bg']}; }}
    QFrame#Sidebar {{ background: {p['panel']}; border-right: 1px solid {p['border']}; }}
    QFrame#TopBar {{ background: {p['panel']}; border-bottom: 1px solid {p['border']}; }}
    QLabel#Muted {{ color: {p['muted']}; }}
    QLabel#Faint {{ color: {p['faint']}; }}
    QLabel#Title {{ color: {p['text']}; font-weight: 600; }}
    QLabel#Accent {{ color: {p['accent']}; font-weight: 600; }}
    QListWidget {{
        background: {p['panel']};
        border: none;
        outline: 0;
        padding: 4px;
    }}
    QListWidget::item {{
        padding: 8px 10px;
        border-radius: 6px;
        color: {p['muted']};
    }}
    QListWidget::item:selected {{
        background: {p['panel3']};
        color: {p['text']};
    }}
    QListWidget::item:hover {{ background: {p['panel2']}; }}
    QTabWidget::pane {{ border: none; background: {p['bg']}; }}
    QTabBar::tab {{
        background: {p['panel']};
        color: {p['muted']};
        padding: 7px 14px;
        border: 1px solid {p['border']};
        border-bottom: none;
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
        margin-right: 2px;
    }}
    QTabBar::tab:selected {{ background: {p['panel2']}; color: {p['text']}; }}
    QTextBrowser#Transcript {{
        background: {p['bg']};
        border: none;
        padding: 14px;
        selection-background-color: {p['selection']};
    }}
    QPlainTextEdit#Composer {{
        background: {p['panel2']};
        border: 1px solid {p['border']};
        border-radius: 8px;
        padding: 8px;
        color: {p['text']};
        selection-background-color: {p['selection']};
    }}
    QPlainTextEdit#Composer:focus {{ border: 1px solid {p['accent']}; }}
    QTextEdit, QPlainTextEdit {{
        background: {p['panel2']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        color: {p['text']};
        selection-background-color: {p['selection']};
    }}
    QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
        background: {p['panel2']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 5px 8px;
        color: {p['text']};
        selection-background-color: {p['selection']};
    }}
    QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
        border: 1px solid {p['accent']};
    }}
    QComboBox QAbstractItemView {{
        background: {p['panel2']};
        color: {p['text']};
        selection-background-color: {p['accent']};
        selection-color: {p['on_accent']};
        border: 1px solid {p['border']};
    }}
    QPushButton {{
        background: {p['panel2']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 6px 12px;
        color: {p['text']};
    }}
    QPushButton:hover {{ background: {p['panel3']}; }}
    QPushButton#Primary {{
        background: {p['accent']};
        border: none;
        color: {p['on_accent']};
        font-weight: 600;
    }}
    QPushButton#Primary:hover {{ background: {p['accent_hover']}; }}
    QPushButton#Danger {{ color: {p['danger']}; }}
    QFrame#BranchBar {{ background: transparent; border: none; }}
    QPushButton#BranchChip {{
        background: transparent;
        border: 1px solid {p['border']};
        border-radius: 9px;
        padding: 1px 10px;
        color: {p['muted']};
        font-size: 0.9em;
    }}
    QPushButton#BranchChip:hover {{ background: {p['panel2']}; color: {p['text']}; }}
    QPushButton#BranchChipActive {{
        background: {p['accent']};
        border: 1px solid {p['accent']};
        border-radius: 9px;
        padding: 1px 10px;
        color: {p['on_accent']};
        font-weight: 600;
        font-size: 0.9em;
    }}
    QToolButton {{
        background: transparent;
        border: none;
        border-radius: 6px;
        padding: 5px;
        color: {p['muted']};
    }}
    QToolButton:hover {{ background: {p['panel2']}; color: {p['text']}; }}
    QCheckBox {{ color: {p['text']}; spacing: 6px; }}
    QCheckBox::indicator {{
        width: 15px; height: 15px;
        border: 1px solid {p['border']};
        border-radius: 3px;
        background: {p['panel2']};
    }}
    QCheckBox::indicator:checked {{ background: {p['accent']}; border-color: {p['accent']}; }}
    QMenu {{
        background: {p['panel2']};
        color: {p['text']};
        border: 1px solid {p['border']};
        padding: 5px;
    }}
    QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {p['accent']}; color: {p['on_accent']}; }}
    QScrollBar:vertical {{
        background: {p['bg']};
        width: 10px;
        margin: 0;
    }}
    QScrollBar::handle:vertical {{
        background: {p['panel3']};
        border-radius: 5px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {p['muted']}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{
        background: {p['bg']};
        height: 10px;
        margin: 0;
    }}
    QScrollBar::handle:horizontal {{
        background: {p['panel3']};
        border-radius: 5px;
        min-width: 28px;
    }}
    QScrollBar::handle:horizontal:hover {{ background: {p['muted']}; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QScrollArea#SettingsScroll, QScrollArea#SettingsScroll > QWidget > QWidget {{
        background: {p['bg']};
        border: none;
    }}
    QWidget#SettingsPage {{ background: {p['bg']}; }}
    QStatusBar {{ background: {p['panel']}; color: {p['muted']}; border-top: 1px solid {p['border']}; }}
    QDockWidget {{ color: {p['text']}; }}
    QDockWidget::title {{
        background: {p['panel']};
        padding: 5px 8px;
        border-bottom: 1px solid {p['border']};
    }}
    QSplitter::handle {{ background: {p['border']}; }}
    QMessageBox {{ background: {p['panel']}; }}
    QLabel#EggSponsorTitle {{ color: {p['accent']}; font-weight: 600; }}
    QFrame#EggDivider {{ color: {p['border']}; background: {p['border']}; max-height: 1px; border: none; }}
    QFrame#ToolSide {{
        background: {p['panel']};
        border: 1px solid {p['border']};
        border-radius: 10px;
    }}
    QFrame#ToolWork {{
        background: {p['panel']};
        border: 1px solid {p['border']};
        border-radius: 10px;
    }}
    QLabel#ToolSideTitle {{ color: {p['muted']}; font-size: 0.85em; font-weight: 600; padding: 2px 4px; }}
    QLabel#ToolGroupLabel {{ color: {p['accent']}; font-size: 0.85em; font-weight: 600; }}
    QLabel#ToolTitle {{ color: {p['text']}; font-size: 17px; font-weight: 700; }}
    QLabel#ToolIoLabel {{ color: {p['muted']}; font-size: 0.85em; font-weight: 600; }}
    QLabel#ToolArrow {{ color: {p['faint']}; font-size: 16px; }}
    QLabel#ToolStatus {{ color: {p['muted']}; font-size: 0.9em; }}
    QFrame#ToolDivider {{ background: {p['border']}; border: none; max-height: 1px; }}
    QFrame#ToolFeatureCard {{
        background: {p['panel2']};
        border: 1px solid {p['border']};
        border-radius: 8px;
    }}
    QFrame#ToolFeatureCard:hover {{ border: 1px solid {p['accent']}; }}
    QPushButton#ToolFeatureButton {{
        text-align: left;
        font-weight: 600;
        font-size: 13px;
        color: {p['text']};
        background: transparent;
        border: none;
        padding: 0;
    }}
    QPushButton#ToolFeatureButton:hover {{ background: transparent; color: {p['accent']}; }}
    QLabel#ToolFeatureHint {{ color: {p['muted']}; font-size: 0.8em; background: transparent; border: none; }}
    """


def apply_theme(
    app: QApplication,
    name: str,
    font_size: int = 10,
    custom: dict[str, str] | None = None,
) -> None:
    app.setStyle("Fusion")
    app.setStyleSheet(stylesheet(name, custom))
    family = "Microsoft YaHei UI"
    app.setFont(QFont(family, max(8, min(18, int(font_size)))))
