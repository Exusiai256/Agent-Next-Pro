"""Pro 主窗口

Qt 信号 + SQLite + tab 页，和 Flash 的 Tk 单窗口不是一回事
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QAbstractSpinBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    QDockWidget,
    QDialogButtonBox,
    QFormLayout,
    QSpinBox,
    QDoubleSpinBox,
    QCheckBox,
)

from .. import api, envcheck, harness, tavern, transcript
from ..i18n import get_language, set_language, t, translate_qt_tree
from ..prompt_import import extract_prompt
from .chat import ChatTab, confirm_auto_approve, confirm_full_access
from .color_picker import ColorPickerDialog
from .theme import (
    CUSTOM_DEFAULTS,
    CUSTOM_OPTIONAL,
    THEME_LABELS,
    apply_theme,
    build_custom_palette,
    palette,
)
from .tools import ToolsDialog


PROVIDER_PRESETS = {
    "自定义": ("", "", "openai"),
    "DeepSeek": ("https://api.deepseek.com", "deepseek-chat", "openai"),
    "OpenAI": ("https://api.openai.com/v1", "gpt-4o-mini", "openai"),
    "Claude (Anthropic)": ("https://api.anthropic.com", "claude-sonnet-4-5", "anthropic"),
    "xAI (Grok)": ("https://api.x.ai/v1", "grok-4", "xai"),
    "Ollama": ("http://127.0.0.1:11434/v1", "qwen2.5:7b", "openai"),
    "LM Studio": ("http://127.0.0.1:1234/v1", "本地模型", "openai"),
}

API_STYLE_LABELS: tuple[tuple[str, str], ...] = (
    ("openai", "OpenAI 兼容（DeepSeek / 中转站 / 本地模型）"),
    ("anthropic", "Claude（Anthropic Messages）"),
    ("xai", "xAI（Grok）"),
)
API_STYLE_HINTS = {
    "openai": "走 /chat/completions，DeepSeek、多数中转站和本地模型都选这个。",
    "anthropic": "走 /v1/messages，使用 x-api-key 和 anthropic-version；模型名如 claude-sonnet-4-5。",
    "xai": "走 /v1/chat/completions，使用 Authorization: Bearer；官方地址可只填 https://api.x.ai。",
}

EASTER_EGG_LINES: tuple[str, ...] = (
    "为了造这个东西，我们费了无数个日夜，消费了约10亿Token",
    "感谢您选择Agent Next Pro，我们将会做得更好",
    "如果您有问题可以通过\\Issues告诉我，我将会花费亿小点token来完成修复",
    "非常感谢您支持我",
    "目前我正在开发其他项目",
    "Stay tuned.",
)

# 关于页的「制作人」那一块：彩蛋就藏在这块上（连点 5 次）
MAKER_LINES: tuple[str, ...] = (
    "制作人：Exusiai256",
    "使用 DeepSeek Harness",
    "花费 75.8CNY 制作",
)

# 开源协议声明（关于页展示）：AGPL-3.0 允许商用，不附加商业使用限制
LICENSE_LINES: tuple[str, ...] = (
    "开源协议：AGPL-3.0",
    "可自由使用、修改、分发（包括商用）；衍生作品需同样以 AGPL-3.0 开源",
)

# 赞助那一块（点它没有彩蛋）
SPONSOR_LINES: tuple[str, ...] = (
    "感谢 FuCube 提供 API 支持",
    "fucu.be",
)


class ClickLabel(QLabel):
    """能点的 QLabel。"""

    clicked = Signal()

    def mousePressEvent(self, event):  # noqa: N802 - Qt 命名
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class MakerBlock(QFrame):
    """关于页里的「制作人」那一块（制作人 / 使用 DeepSeek Harness / 花费）。

    彩蛋就藏在这块上：连点 5 次弹出开发者留言。赞助那一块（FuCube / fucu.be）不算。
    子标签默认不接收鼠标事件，点击会冒泡到这里。
    """

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("MakerBlock")
        self.setCursor(Qt.PointingHandCursor)
        self.labels: list[QLabel] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

    def add_line(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("Muted")
        label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        layout = self.layout()
        if layout is not None:
            layout.addWidget(label)
        self.labels.append(label)
        return label

    def mousePressEvent(self, event):  # noqa: N802 - Qt 命名
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class EasterEggDialog(QDialog):
    """关于页里连点「制作人」那一块 5 次拉起的彩蛋窗口。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("开发者的话")
        self.resize(620, 360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 22)
        layout.setSpacing(12)
        for line in EASTER_EGG_LINES:
            label = QLabel(line)
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setStyleSheet("font-size: 15px;")
            layout.addWidget(label)
        layout.addSpacing(6)
        divider = QFrame()
        divider.setFrameShape(QFrame.HLine)
        divider.setObjectName("EggDivider")
        layout.addWidget(divider)
        self.sponsor_title = QLabel("赞助商")
        self.sponsor_title.setObjectName("EggSponsorTitle")
        layout.addWidget(self.sponsor_title)
        self.sponsor_labels: list[QLabel] = []
        for line in SPONSOR_LINES:
            label = QLabel(line)
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setObjectName("Muted")
            layout.addWidget(label)
            self.sponsor_labels.append(label)
        owner = parent
        theme_name = getattr(owner, "theme_name", None)
        theme_custom = getattr(owner, "theme_custom", None)
        if not theme_name:
            parent_window = getattr(owner, "parent", None)
            theme_name = getattr(parent_window, "theme_name", "dark")
            theme_custom = getattr(parent_window, "theme_custom", None)
        accent = palette(str(theme_name or "dark"), theme_custom)["accent"]
        self.sponsor_link = QLabel(
            f"<a href='https://fucu.be' style='color:{accent};'>fucu.be</a>"
        )
        self.sponsor_link.setOpenExternalLinks(True)
        self.sponsor_link.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.sponsor_link.setToolTip("打开 fucu.be")
        layout.addWidget(self.sponsor_link)
        layout.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    @staticmethod
    def text() -> str:
        return "\n".join(EASTER_EGG_LINES)

    @staticmethod
    def sponsor_text() -> str:
        return "\n".join(SPONSOR_LINES)


class MainWindow(QMainWindow):
    def __init__(self, db, data_dir: Path, console: bool = False):
        super().__init__()
        self.db = db
        self.data_dir = Path(data_dir)
        self.console_process = None
        self._closing = False
        log_dir = self.data_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / f"pro-{datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}.log"
        self.log_handle = open(self.log_path, "a", encoding="utf-8", buffering=1)
        self.theme_name = str(self.db.get_setting("theme", "dark"))
        self.theme_custom = self.db.get_setting("theme_custom", {}) or {}
        self.font_size = int(self.db.get_setting("font_size", 10))
        self.active_profile_id = self.db.ensure_default_profile()
        self.setWindowTitle("Agent Next Pro")
        self.resize(1280, 820)
        self.setMinimumSize(980, 640)
        self._build()
        apply_theme(
            QApplication.instance(), self.theme_name, self.font_size, self.theme_custom
        )
        self.refresh_chrome()
        translate_qt_tree(self)
        self.refresh_profiles()
        self.refresh_sessions()
        self.new_chat()
        self.statusBar().showMessage(
            f"Python {sys.version.split()[0]} · PySide6 {self._pyside_version()}"
        )
        self.append_log("BOOT", f"Agent Next Pro starting log={self.log_path}")
        self.append_log("ENV", envcheck.report())
        if console:
            QTimer.singleShot(220, self.launch_console)


    def _build(self) -> None:
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(250)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 16, 14, 14)
        side.setSpacing(8)

        brand_row = QHBoxLayout()
        brand = QLabel("Agent Next")
        brand.setObjectName("Title")
        brand.setStyleSheet("font-size: 17px;")
        brand_row.addWidget(brand)
        pro = QLabel("PRO")
        pro.setObjectName("Accent")
        self.pro_badge = pro
        brand_row.addWidget(pro)
        brand_row.addStretch(1)
        side.addLayout(brand_row)
        sub = QLabel("多标签 · SQLite · 附件")
        sub.setObjectName("Faint")
        side.addWidget(sub)

        self.profile_combo = QComboBox()
        self.profile_combo.currentIndexChanged.connect(self._profile_changed)
        side.addWidget(self.profile_combo)

        new_btn = QPushButton("＋ 新建对话")
        new_btn.setObjectName("Primary")
        new_btn.clicked.connect(self.new_chat)
        side.addWidget(new_btn)

        self.session_search = QLineEdit()
        self.session_search.setPlaceholderText("搜索消息…")
        self.session_search.returnPressed.connect(self.open_search)
        side.addWidget(self.session_search)

        self.session_list = QListWidget()
        self.session_list.itemDoubleClicked.connect(self._open_item)
        self.session_list.itemClicked.connect(self._open_item)
        self.session_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.session_list.customContextMenuRequested.connect(self._session_menu)
        side.addWidget(self.session_list, 1)

        for label, slot in (
            ("工具箱", self.open_tools),
            ("设置", self.open_settings),
        ):
            button = QPushButton(label)
            button.clicked.connect(slot)
            side.addWidget(button)
        root.addWidget(sidebar)

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        root.addWidget(self.tabs, 1)
        self.setCentralWidget(central)

        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setObjectName("Console")
        self.console.setStyleSheet("font-family: Cascadia Mono, Consolas; font-size: 9pt;")
        dock = QDockWidget("Developer Console · 原始请求与 SSE", self)
        dock.setObjectName("DevConsole")
        dock.setWidget(self.console)
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)
        self.console_dock = dock
        dock.hide()

        self._make_actions()
        self.statusBar().showMessage("就绪")

    def _make_actions(self) -> None:
        def action(text: str, shortcut: str, slot):
            item = QAction(text, self)
            item.setShortcut(QKeySequence(shortcut))
            item.triggered.connect(slot)
            self.addAction(item)
            return item

        action("新建对话", "Ctrl+N", self.new_chat)
        action("搜索", "Ctrl+F", self.open_search)
        action("命令面板", "Ctrl+K", self.open_palette)
        action("设置", "Ctrl+,", self.open_settings)
        action("导入", "Ctrl+O", self.import_dialog)
        action("导出", "Ctrl+Shift+E", self.export_dialog)
        action("工具箱", "Ctrl+T", self.open_tools)
        action("媒体生成", "Ctrl+Shift+M", self.open_media)
        action("开发控制台", "Ctrl+`", self.toggle_console)


    @staticmethod
    def _pyside_version() -> str:
        try:
            import PySide6

            return PySide6.__version__
        except Exception:
            return "未知"

    def refresh_profiles(self) -> None:
        profiles = self.db.list_profiles()
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        for profile in profiles:
            self.profile_combo.addItem(str(profile["name"]), profile["id"])
        for index in range(self.profile_combo.count()):
            if self.profile_combo.itemData(index) == self.active_profile_id:
                self.profile_combo.setCurrentIndex(index)
                break
        self.profile_combo.blockSignals(False)

    def _profile_changed(self, _index: int) -> None:
        profile_id = self.profile_combo.currentData()
        if profile_id:
            self.active_profile_id = int(profile_id)
            self.db.set_setting("active_profile_id", self.active_profile_id)
            tab = self.tabs.currentWidget()
            if isinstance(tab, ChatTab):
                tab.refresh_profile_label()

    def refresh_sessions(self) -> None:
        current = self.tabs.currentWidget() if self.tabs.count() else None
        selected = current.session_id if isinstance(current, ChatTab) else None
        self.session_list.blockSignals(True)
        self.session_list.clear()
        for session in self.db.list_sessions():
            item = QListWidgetItem(
                f"{session['title']}    {session.get('message_count', 0)}"
            )
            item.setData(Qt.UserRole, session["id"])
            item.setToolTip(session.get("updated_at", ""))
            self.session_list.addItem(item)
            if session["id"] == selected:
                self.session_list.setCurrentItem(item)
        self.session_list.blockSignals(False)

    def _open_item(self, item: QListWidgetItem) -> None:
        self.open_session(int(item.data(Qt.UserRole)))

    def _session_menu(self, pos) -> None:
        item = self.session_list.itemAt(pos)
        if not item:
            return
        session_id = int(item.data(Qt.UserRole))
        menu = QMenu(self)
        rename = menu.addAction("重命名")
        delete = menu.addAction("删除")
        chosen = menu.exec(self.session_list.mapToGlobal(pos))
        if chosen == rename:
            title, ok = QInputDialog.getText(
                self, "重命名", "标题：", text=item.text().split("    ")[0]
            )
            if ok and title.strip():
                self.db.rename_session(session_id, title)
                self.refresh_sessions()
        elif chosen == delete:
            if QMessageBox.question(self, "删除", "删除这个对话？") == QMessageBox.Yes:
                self.db.delete_session(session_id)
                for index in range(self.tabs.count()):
                    widget = self.tabs.widget(index)
                    if isinstance(widget, ChatTab) and widget.session_id == session_id:
                        self.close_tab(index)
                        break
                self.refresh_sessions()


    def new_chat(self) -> None:
        session_id = self.db.create_session("新对话", self.active_profile_id)
        self.open_session(session_id)

    def open_session(self, session_id: int) -> None:
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if isinstance(widget, ChatTab) and widget.session_id == session_id:
                self.tabs.setCurrentIndex(index)
                return
        tab = ChatTab(self, session_id)
        tab.changed.connect(self._session_changed)
        tab.log_signal.connect(self.append_log)
        self.tabs.addTab(tab, self._tab_title(session_id))
        self.tabs.setCurrentWidget(tab)
        self.refresh_sessions()

    def _tab_title(self, session_id: int) -> str:
        session = self.db.get_session(session_id)
        return str(session.get("title") if session else "新对话")

    def _session_changed(self, session_id: int) -> None:
        for index in range(self.tabs.count()):
            if self.tabs.widget(index) is not None and getattr(
                self.tabs.widget(index), "session_id", None
            ) == session_id:
                self.tabs.setTabText(index, self._tab_title(session_id))
        self.refresh_sessions()

    def close_tab(self, index: int) -> None:
        widget = self.tabs.widget(index)
        if isinstance(widget, ChatTab):
            if widget.busy:
                if (
                    QMessageBox.question(
                        self,
                        "还在生成",
                        "这个对话还在生成，确定关闭？",
                    )
                    != QMessageBox.Yes
                ):
                    return
                widget.stop()
        self.tabs.removeTab(index)
        widget.deleteLater()
        self.refresh_sessions()

    def fork_session(self, session_id: int, count: int) -> None:
        source = self.db.get_session(session_id)
        if not source:
            return
        new_id = self.db.create_session(
            "分叉 · " + str(source.get("title") or "新对话"),
            source.get("profile_id") or self.active_profile_id,
            str(source.get("system_prompt") or ""),
        )
        for message in self.db.messages(session_id)[:count]:
            self.db.add_message(
                new_id,
                message.get("role", "user"),
                message.get("content", ""),
                reasoning=message.get("reasoning", ""),
                attachments=message.get("attachments") or [],
                model=message.get("model", ""),
                usage=message.get("usage") or {},
                tool_calls=message.get("tool_calls") or [],
                tool_call_id=message.get("tool_call_id", ""),
                tool_name=message.get("tool_name", ""),
            )
        self.open_session(new_id)


    def import_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "导入对话",
            str(Path.home()),
            "Agent Next (*.ant *.json *.jsonl *.txt);;专有兼容格式 (*.ant);;高兼容格式 (*.json);;所有文件 (*.*)",
        )
        for raw in paths:
            path = Path(raw)
            try:
                prompt = ""
                if path.suffix.lower() == ".jsonl":
                    messages = tavern.load_chat_file(path)
                    title = path.stem
                    notes = ""
                else:
                    title, messages, notes, prompt = transcript.load_conversation(path)
            except (transcript.ImportError_, ValueError) as exc:
                QMessageBox.warning(self, "导入失败", f"{path.name}\n{exc}")
                continue
            session_id = self.db.create_session(
                title or path.stem, self.active_profile_id, prompt
            )
            for message in messages:
                self.db.add_message(
                    session_id,
                    message.get("role", "user"),
                    message.get("content", ""),
                    reasoning=message.get("reasoning", ""),
                )
            self.open_session(session_id)
            self.statusBar().showMessage(f"已导入 {len(messages)} 条消息", 5000)
        self.refresh_sessions()

    def export_dialog(self) -> None:
        tab = self.tabs.currentWidget()
        if not isinstance(tab, ChatTab):
            return
        messages = self.db.messages(tab.session_id)
        if not messages:
            return
        title = self._tab_title(tab.session_id)
        path, selected = QFileDialog.getSaveFileName(
            self,
            "导出对话文件",
            str(Path.home() / (title[:40] + ".ant")),
            "专有兼容格式 (*.ant);;高兼容格式 (*.json);;Markdown (*.md)",
        )
        if not path:
            return
        target = Path(path)
        profile = self.db.get_profile(self.active_profile_id) or {}
        prompt = str((self.db.get_session(tab.session_id) or {}).get("system_prompt") or "")
        if target.suffix.lower() == ".md" or "Markdown" in selected:
            content = transcript.render_markdown(title, messages)
        elif target.suffix.lower() == ".json" or "高兼容格式" in selected:
            content = transcript.render_high_compat(
                title, messages, api=str(profile.get("model") or ""), prompt=prompt
            )
        else:
            content = transcript.render_ant(
                title, messages, api=str(profile.get("model") or ""), prompt=prompt
            )
        target.write_text(content, encoding="utf-8")
        self.statusBar().showMessage(f"已导出 {target.name}", 5000)

    def export_all(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择导出目录", str(Path.home()))
        if not folder:
            return
        count = 0
        profile = self.db.get_profile(self.active_profile_id) or {}
        for session in self.db.list_sessions():
            messages = self.db.messages(session["id"])
            if not messages:
                continue
            safe = "".join(
                char for char in str(session["title"]) if char not in '\\/:*?"<>|'
            ).strip()[:50] or f"session-{session['id']}"
            target = Path(folder) / f"{safe}.ant"
            index = 1
            while target.exists():
                target = Path(folder) / f"{safe}-{index}.ant"
                index += 1
            target.write_text(
                transcript.render_ant(
                    str(session["title"]),
                    messages,
                    api=str(profile.get("model") or ""),
                    prompt=str(session.get("system_prompt") or ""),
                ),
                encoding="utf-8",
            )
            count += 1
        self.statusBar().showMessage(f"已导出 {count} 个会话", 5000)


    def open_search(self) -> None:
        dialog = SearchDialog(self)
        if self.session_search.text().strip():
            dialog.query.setText(self.session_search.text().strip())
            dialog.run_search()
        dialog.exec()

    def open_usage(self) -> None:
        UsageDialog(self).exec()

    def open_tools(self) -> None:
        dialog = ToolsDialog(self)
        dialog.feature_requested.connect(self._run_toolbox_feature)
        dialog.exec()

    def _run_toolbox_feature(self, key: str) -> None:
        """工具箱里点开的 Pro 功能：等工具箱关掉之后再打开对应窗口。"""
        slots = {
            "media": "open_media",
            "usage": "open_usage",
            "import": "import_dialog",
            "editor": "open_editor",
        }
        slot_name = slots.get(key)
        slot = getattr(self, slot_name, None) if slot_name else None
        if slot is not None:
            QTimer.singleShot(0, slot)

    def open_tools_for_test(self) -> ToolsDialog:
        return ToolsDialog(self)

    def open_media(self) -> None:
        from .media_dialog import MediaDialog

        MediaDialog(self).exec()

    def open_media_for_test(self) -> Any:
        """测试用：构造但不 exec 的媒体生成对话框。"""
        from .media_dialog import MediaDialog

        return MediaDialog(self)

    def open_editor(self) -> None:
        from .editor import EditorDialog

        EditorDialog(self).exec()

    def open_palette(self) -> None:
        CommandPalette(self).exec()

    def open_settings(self) -> None:
        dialog = SettingsDialog(self)
        if dialog.exec() == QDialog.Accepted:
            self.active_profile_id = int(
                self.db.get_setting("active_profile_id", self.active_profile_id)
            )
            self.refresh_profiles()
            self.theme_name = str(self.db.get_setting("theme", "dark"))
            self.theme_custom = self.db.get_setting("theme_custom", {}) or {}
            self.font_size = int(self.db.get_setting("font_size", 10))
            set_language(str(self.db.get_setting("language", "zh")))
            apply_theme(
                QApplication.instance(), self.theme_name, self.font_size, self.theme_custom
            )
            self.refresh_chrome()
            self.apply_language()
            for index in range(self.tabs.count()):
                widget = self.tabs.widget(index)
                if isinstance(widget, ChatTab):
                    widget.refresh_theme()
                    widget.refresh_harness()
            self.refresh_sessions()

    def refresh_chrome(self) -> None:
        """主窗口里不走 QSS 的一点点颜色（PRO 小徽章）跟着主题走。"""
        accent = palette(self.theme_name, self.theme_custom)["accent"]
        self.pro_badge.setStyleSheet(
            f"font-size: 9px; padding: 2px 6px; border: 1px solid {accent}; border-radius: 4px;"
        )
        icon = Path(__file__).resolve().parents[2] / "icon.png"
        if not icon.exists():
            icon = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "icon.png"
        if icon.exists():
            from PySide6.QtGui import QIcon

            self.setWindowIcon(QIcon(str(icon)))

    def apply_language(self) -> None:
        translate_qt_tree(self)
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if isinstance(widget, ChatTab) and hasattr(widget, "refresh_i18n"):
                widget.refresh_i18n()
        self.refresh_profiles()
        self.refresh_sessions()

    def toggle_console(self) -> None:
        self.console_dock.setVisible(not self.console_dock.isVisible())

    def launch_console(self) -> None:
        if self.console_process is not None and self.console_process.poll() is None:
            return
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if not shell:
            return
        path = str(self.log_path).replace("'", "''")
        command = (
            "$Host.UI.RawUI.WindowTitle='Agent Next Pro Console'; "
            f"Get-Content -Encoding UTF8 -Wait -Tail 200 '{path}'"
        )
        try:
            self.console_process = subprocess.Popen(
                [shell, "-NoLogo", "-NoExit", "-Command", command],
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
            self.append_log("CONSOLE", f"started {shell}")
        except OSError as exc:
            self.append_log("ERROR", f"console start failed: {exc}")

    def append_log(self, tag: str, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        clipped = str(text)
        if len(clipped) > 8000:
            clipped = clipped[:8000] + "\n… 截断"
        line = f"{stamp} [{tag}] {clipped}"
        try:
            self.log_handle.write(line + "\n")
        except Exception:
            pass
        self.console.appendPlainText(line)
        if self.console.document().blockCount() > 3000:
            cursor = self.console.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            cursor.movePosition(cursor.MoveOperation.Down, cursor.MoveMode.KeepAnchor, 500)
            cursor.removeSelectedText()

    def closeEvent(self, event) -> None:
        self._closing = True
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if isinstance(widget, ChatTab) and widget.busy:
                widget.stop()
        if self.console_process is not None and self.console_process.poll() is None:
            try:
                self.console_process.terminate()
            except OSError:
                pass
        try:
            self.log_handle.close()
        except Exception:
            pass
        self.db.close()
        super().closeEvent(event)



class SettingsDialog(QDialog):
    models_ready = Signal(object)

    def __init__(self, parent: MainWindow):
        super().__init__(parent)
        self.parent = parent
        self.db = parent.db
        self.current_id: int | None = None
        self._scroll_areas: list[QScrollArea] = []
        self.models_ready.connect(self._models_loaded)
        self.setWindowTitle("Agent Next Pro · 设置")
        # 设置项多，窗口高度不能超过当前屏幕可用高度，否则底部按钮点不到
        screen = parent.screen() if isinstance(parent, QWidget) else None
        if screen is None:
            screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else None
        if available is not None and available.width() > 0 and available.height() > 0:
            width = min(760, max(520, available.width() - 80))
            height = min(720, max(380, available.height() - 120))
        else:
            width, height = 720, 620
        self.resize(width, height)
        self.setMinimumSize(min(520, width), min(380, height))
        self._build()
        self._install_wheel_forwarding()
        self.language.setCurrentText(
            "English" if get_language() == "en" else "中文"
        )
        translate_qt_tree(self)
        buttons = self.findChild(QDialogButtonBox)
        if buttons is not None:
            buttons.button(QDialogButtonBox.Save).setText(t("保存"))
            buttons.button(QDialogButtonBox.Cancel).setText(t("取消"))
        self._load_profiles()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        tabs = QTabWidget()
        self.tabs = tabs
        root.addWidget(tabs, 1)

        def add_page(widget: QWidget, title: str) -> None:
            # 每一页都放进滚动区：内容再长也能滚，窗口高度永远不会被内容撑出屏幕
            area = QScrollArea()
            area.setObjectName("SettingsScroll")
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            area.setWidget(widget)
            self._scroll_areas.append(area)
            tabs.addTab(area, title)

        connection = QWidget()
        connection.setObjectName("SettingsPage")
        form = QFormLayout(connection)
        self.preset = QComboBox()
        self.preset.addItems(list(PROVIDER_PRESETS))
        self.preset.currentTextChanged.connect(self._apply_preset)
        form.addRow("服务预设", self.preset)
        self.profile_combo = QComboBox()
        self.profile_combo.currentIndexChanged.connect(self._profile_selected)
        row = QHBoxLayout()
        row.addWidget(self.profile_combo, 1)
        add_btn = QPushButton("新建")
        add_btn.clicked.connect(self._new_profile)
        del_btn = QPushButton("删除")
        del_btn.setObjectName("Danger")
        del_btn.clicked.connect(self._delete_profile)
        row.addWidget(add_btn)
        row.addWidget(del_btn)
        form.addRow("配置档案", row)
        self.name = QLineEdit()
        form.addRow("名称", self.name)
        self.base = QLineEdit()
        form.addRow("接口地址", self.base)
        self.api_style = QComboBox()
        for value, label in API_STYLE_LABELS:
            self.api_style.addItem(label, value)
        self.api_style.currentIndexChanged.connect(self._api_style_changed)
        form.addRow("协议风格", self.api_style)
        self.api_style_hint = QLabel("")
        self.api_style_hint.setObjectName("Faint")
        self.api_style_hint.setWordWrap(True)
        form.addRow("", self.api_style_hint)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        key_row = QHBoxLayout()
        key_row.addWidget(self.key, 1)
        show = QCheckBox("显示")
        show.toggled.connect(
            lambda checked: self.key.setEchoMode(
                QLineEdit.Normal if checked else QLineEdit.Password
            )
        )
        key_row.addWidget(show)
        form.addRow("API Key", key_row)
        self.model = QLineEdit()
        model_row = QHBoxLayout()
        model_row.addWidget(self.model, 1)
        fetch = QPushButton("拉取列表")
        fetch.clicked.connect(self._fetch_models)
        model_row.addWidget(fetch)
        form.addRow("模型", model_row)
        self.max_tokens = QSpinBox()
        self.max_tokens.setRange(1, 1_048_576)
        self.max_tokens.setValue(4096)
        form.addRow("Max tokens", self.max_tokens)
        self.temperature = QDoubleSpinBox()
        self.temperature.setRange(0, 2)
        self.temperature.setSingleStep(0.1)
        self.temperature.setValue(0.7)
        form.addRow("Temperature", self.temperature)
        self.top_p = QDoubleSpinBox()
        self.top_p.setRange(0, 1)
        self.top_p.setSingleStep(0.05)
        self.top_p.setValue(1.0)
        form.addRow("Top P", self.top_p)
        self.reasoning = QComboBox()
        self.reasoning.addItems(["off", "low", "medium", "high", "max"])
        form.addRow("思考强度", self.reasoning)
        self.send_thinking_off = QCheckBox(
            "Off 时向接口声明 enable_thinking=false（仅部分接口支持）"
        )
        form.addRow("", self.send_thinking_off)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 3600)
        self.timeout.setValue(120)
        form.addRow("超时（秒）", self.timeout)
        self.context_limit = QSpinBox()
        self.context_limit.setRange(8000, 2_000_000)
        self.context_limit.setSingleStep(8000)
        self.context_limit.setValue(160000)
        form.addRow("上下文上限 tokens", self.context_limit)
        self.stream = QCheckBox("流式输出")
        self.stream.setChecked(True)
        form.addRow("", self.stream)
        retry_row = QHBoxLayout()
        self.auto_retry = QCheckBox("自动重试")
        self.auto_retry.setChecked(True)
        retry_row.addWidget(self.auto_retry)
        retry_row.addWidget(QLabel("次数"))
        self.retry_count = QSpinBox()
        self.retry_count.setRange(0, 10)
        self.retry_count.setValue(2)
        retry_row.addWidget(self.retry_count)
        retry_row.addWidget(QLabel("间隔（秒）"))
        self.retry_delay = QDoubleSpinBox()
        self.retry_delay.setRange(0, 60)
        self.retry_delay.setDecimals(1)
        self.retry_delay.setSingleStep(0.5)
        self.retry_delay.setValue(2.0)
        retry_row.addWidget(self.retry_delay)
        retry_row.addStretch(1)
        form.addRow("错误重试", retry_row)
        retry_hint = QLabel("只重试还没拿到正文前的断线、限流和 5xx；已经收到内容不重来")
        retry_hint.setObjectName("Faint")
        form.addRow("", retry_hint)
        self.prompt = QPlainTextEdit()
        self.prompt.setMinimumHeight(90)
        self.prompt.setMaximumHeight(140)
        self.prompt.setPlainText("你是一个靠谱、直接、不绕弯子的助手。默认用中文回答。")
        form.addRow("系统提示词", self.prompt)
        prompt_actions = QHBoxLayout()
        prompt_actions.addStretch(1)
        prompt_btn = QPushButton("导入提示词（.md/.json/…）")
        prompt_btn.clicked.connect(self._import_prompt)
        prompt_actions.addWidget(prompt_btn)
        prompt_export_btn = QPushButton("导出提示词 (.md)")
        prompt_export_btn.clicked.connect(self._export_prompt)
        prompt_actions.addWidget(prompt_export_btn)
        form.addRow("", prompt_actions)
        add_page(connection, "连接")

        appearance = QWidget()
        appearance.setObjectName("SettingsPage")
        af = QFormLayout(appearance)
        self.language = QComboBox()
        self.language.addItems(["中文", "English"])
        af.addRow("语言", self.language)
        self.theme = QComboBox()
        for key, label in THEME_LABELS:
            self.theme.addItem(label, key)
        self.theme.currentIndexChanged.connect(self._theme_changed)
        af.addRow("主题", self.theme)
        self.custom_row = QHBoxLayout()
        self.theme_custom_preview = QLabel("")
        self.custom_row.addWidget(self.theme_custom_preview, 1)
        self.custom_color_btn = QPushButton("打开调色盘…")
        self.custom_color_btn.clicked.connect(self._pick_custom_colors)
        self.custom_row.addWidget(self.custom_color_btn)
        af.addRow("自定义配色", self.custom_row)
        self.theme_hint = QLabel(
            "深色是原来的默认配色；经典 / 粉色 / 浅蓝是另外调好的几套，保存后立即生效。"
            "选「自定义配色」可以用调色盘挑背景、面板、文字和强调色。"
        )
        self.theme_hint.setObjectName("Faint")
        self.theme_hint.setWordWrap(True)
        af.addRow("", self.theme_hint)
        self.font_size = QSpinBox()
        self.font_size.setRange(8, 18)
        af.addRow("字号", self.font_size)
        hint = QLabel("保存后立即生效")
        hint.setObjectName("Muted")
        af.addRow("", hint)
        add_page(appearance, "外观")

        # ---- HARNESS 页 ----
        harness_page = QWidget()
        harness_page.setObjectName("SettingsPage")
        hf = QFormLayout(harness_page)
        self.harness_enabled = QCheckBox("启用 HARNESS（在对话页底部也可以随时开关）")
        hf.addRow("对话工具", self.harness_enabled)
        hf.addRow("", QLabel("让模型调用：run_shell（PowerShell）、read_file、write_file、list_dir。每次调用工具前都会先弹框问你。"))
        ws_row = QHBoxLayout()
        self.harness_workspace = QLineEdit()
        self.harness_workspace.setPlaceholderText(str(harness.default_workspace()))
        ws_row.addWidget(self.harness_workspace, 1)
        ws_browse = QPushButton("选择目录")
        ws_browse.clicked.connect(self._pick_harness_workspace)
        ws_row.addWidget(ws_browse)
        hf.addRow("工作区", ws_row)
        ws_hint = QLabel(
            "工作区默认是程序目录下的 workspace 文件夹（exe 版在 exe 旁边）。留空就用这个默认位置；"
            "对话页底部勾上 HARNESS 之后，就可以选择工作区权限。"
        )
        ws_hint.setObjectName("Faint")
        ws_hint.setWordWrap(True)
        hf.addRow("", ws_hint)
        self.harness_access_mode = QComboBox()
        for mode_value in harness.ACCESS_MODES:
            self.harness_access_mode.addItem(harness.access_mode_label(mode_value), mode_value)
        self.harness_access_mode.currentIndexChanged.connect(self._access_mode_changed)
        hf.addRow("工作区权限", self.harness_access_mode)
        self.harness_access_hint = QLabel("")
        self.harness_access_hint.setObjectName("Faint")
        self.harness_access_hint.setWordWrap(True)
        hf.addRow("", self.harness_access_hint)
        self.harness_enabled.toggled.connect(self._refresh_settings_harness)
        self.harness_max_rounds = QSpinBox()
        self.harness_max_rounds.setRange(1, 50)
        self.harness_max_rounds.setValue(12)
        hf.addRow("最大轮数", self.harness_max_rounds)
        self.harness_auto_approve = QCheckBox("自动允许所有工具调用（不推荐，除非你完全信任当前模型）")
        self.harness_auto_approve.setToolTip(
            "开启后模型调用工具不会再逐次弹框确认；效率高，但模型写错、删错文件时来不及拦。"
            "开启前会再确认一次。"
        )
        self.harness_auto_approve.toggled.connect(self._auto_approve_toggled)
        hf.addRow("审批", self.harness_auto_approve)
        self.harness_approve_hint = QLabel(
            "默认每次调用工具都先弹框问你。自动允许等于放弃这道确认，只建议在临时机器或完全可信的模型上使用。"
        )
        self.harness_approve_hint.setObjectName("Faint")
        self.harness_approve_hint.setWordWrap(True)
        hf.addRow("", self.harness_approve_hint)
        self.harness_admin_label = QLabel(harness.admin_status_text())
        self.harness_admin_label.setObjectName("Muted")
        self.harness_admin_label.setWordWrap(True)
        hf.addRow("管理员权限", self.harness_admin_label)
        admin_hint = QLabel(
            harness.ADMIN_MESSAGE + "。涉及管理员权限的命令不会被硬闯，会先提示你；"
            "需要时关闭 Pro，右键 run-pro-admin.bat → 以管理员身份运行（或直接双击它，按提示同意提权）。"
            "注意：提权的是整个 Pro 进程，不是单条命令；规则只覆盖常见管理员操作，不是安全边界。"
            "用完请关掉，平时别勾「自动允许所有工具调用」。"
        )
        admin_hint.setObjectName("Faint")
        admin_hint.setWordWrap(True)
        hf.addRow("", admin_hint)
        add_page(harness_page, "HARNESS")

        data = QWidget()
        data.setObjectName("SettingsPage")
        df = QFormLayout(data)
        path = QLabel(str(self.db.path))
        path.setWordWrap(True)
        df.addRow("SQLite 数据库", path)
        df.addRow("", QLabel("Pro 版独立存储，不会动 Flash 的 data/。"))
        env_btn = QPushButton("运行 PY 检测")
        env_btn.clicked.connect(
            lambda: QMessageBox.information(self, "PY 检测", envcheck.report())
        )
        df.addRow("", env_btn)
        add_page(data, "数据")

        about = QWidget()
        about.setObjectName("SettingsPage")
        about_layout = QVBoxLayout(about)
        about_layout.setContentsMargins(24, 24, 24, 24)
        title = QLabel("Agent Next Pro")
        title.setObjectName("Title")
        title.setStyleSheet("font-size: 20px;")
        about_layout.addWidget(title)
        # 制作人那一块（彩蛋：连点 5 次）
        self.maker_block = MakerBlock()
        self.maker_block.setToolTip("点点看？")
        for line in MAKER_LINES:
            self.maker_block.add_line(line)
        self.maker_block.clicked.connect(self._maker_clicked)
        self.maker_label = self.maker_block
        self._maker_clicks = 0
        self._maker_last_click = 0.0
        about_layout.addWidget(self.maker_block)
        about_layout.addSpacing(12)
        # 开源协议声明（AGPL-3.0）：允许商用，不附加商业使用限制
        self.license_block = QFrame()
        self.license_block.setObjectName("SponsorBlock")
        license_layout = QVBoxLayout(self.license_block)
        license_layout.setContentsMargins(0, 0, 0, 0)
        license_layout.setSpacing(4)
        for line in LICENSE_LINES:
            license_label = QLabel(line)
            license_label.setObjectName("Faint")
            license_label.setWordWrap(True)
            license_layout.addWidget(license_label)
        about_layout.addWidget(self.license_block)
        about_layout.addSpacing(18)
        sponsor = QFrame()
        sponsor.setObjectName("SponsorBlock")
        sponsor_layout = QVBoxLayout(sponsor)
        sponsor_layout.setContentsMargins(0, 0, 0, 0)
        sponsor_layout.setSpacing(6)
        for line in SPONSOR_LINES:
            sponsor_layout.addWidget(QLabel(line))
        for index in range(sponsor_layout.count()):
            widget = sponsor_layout.itemAt(index).widget()
            if isinstance(widget, QLabel):
                widget.setObjectName("Faint")
        self.sponsor_block = sponsor
        about_layout.addWidget(self.sponsor_block)
        about_layout.addStretch(1)
        add_page(about, "关于")

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ---- 设置页滚动：滚轮落在下拉框/数字框上时也滚页面，而不是被控件吃掉 ----
    def _current_scroll_area(self) -> QScrollArea | None:
        page = self.tabs.currentWidget()
        return page if isinstance(page, QScrollArea) else None

    def _forward_wheel_to_page(self, event) -> bool:
        area = self._current_scroll_area()
        if area is None:
            return False
        delta = event.angleDelta().y()
        if not delta:
            delta = event.angleDelta().x()
        if not delta:
            return True
        bar = area.verticalScrollBar()
        step = max(20, bar.singleStep()) * 3
        bar.setValue(bar.value() - int(delta / 120 * step))
        event.accept()
        return True

    def _install_wheel_forwarding(self) -> None:
        for widget in self.findChildren(QWidget):
            if isinstance(widget, (QComboBox, QAbstractSpinBox, QPlainTextEdit)):
                widget.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802 - Qt 命名
        if event.type() == QEvent.Wheel:
            if isinstance(obj, (QComboBox, QAbstractSpinBox)):
                if self._forward_wheel_to_page(event):
                    return True
            elif isinstance(obj, QPlainTextEdit):
                # 提示词框内容超出时才自己滚；否则也让滚轮滚整页
                bar = obj.verticalScrollBar()
                if bar is None or bar.maximum() <= bar.minimum():
                    if self._forward_wheel_to_page(event):
                        return True
        return super().eventFilter(obj, event)

    def _load_profiles(self) -> None:
        profiles = self.db.list_profiles()
        self.profiles = profiles
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        for profile in profiles:
            self.profile_combo.addItem(str(profile["name"]), profile["id"])
        self.profile_combo.blockSignals(False)
        active = self.db.get_setting("active_profile_id")
        index = next(
            (i for i, p in enumerate(profiles) if p["id"] == active), 0
        )
        if profiles:
            self.profile_combo.setCurrentIndex(index)
            self._load_profile(profiles[index])
        theme_name = str(self.db.get_setting("theme", "dark"))
        self._custom_colors = dict(CUSTOM_DEFAULTS)
        stored_colors = self.db.get_setting("theme_custom", {}) or {}
        if isinstance(stored_colors, dict):
            for key in tuple(CUSTOM_DEFAULTS) + CUSTOM_OPTIONAL:
                if stored_colors.get(key):
                    self._custom_colors[key] = str(stored_colors[key])
        index = self.theme.findData(theme_name)
        self.theme.blockSignals(True)
        self.theme.setCurrentIndex(index if index >= 0 else 0)
        self.theme.blockSignals(False)
        self.font_size.setValue(int(self.db.get_setting("font_size", 10)))
        self.context_limit.setValue(
            int(self.db.get_setting("context_limit_tokens", 160000))
        )
        self.auto_retry.setChecked(bool(self.db.get_setting("auto_retry", 1)))
        self.retry_count.setValue(int(self.db.get_setting("retry_count", 2)))
        self.retry_delay.setValue(float(self.db.get_setting("retry_delay", 2)))
        self.harness_enabled.setChecked(bool(self.db.get_setting("harness_enabled", 0)))
        self.harness_workspace.setText(str(self.db.get_setting("harness_workspace", "")))
        access_mode = harness.normalize_access_mode(
            self.db.get_setting("harness_access_mode", harness.ACCESS_WORKSPACE)
        )
        access_index = self.harness_access_mode.findData(access_mode)
        self.harness_access_mode.blockSignals(True)
        self.harness_access_mode.setCurrentIndex(access_index if access_index >= 0 else 0)
        self.harness_access_mode.blockSignals(False)
        self.harness_max_rounds.setValue(
            int(self.db.get_setting("harness_max_rounds", 12) or 12)
        )
        self.harness_auto_approve.setChecked(
            bool(self.db.get_setting("harness_auto_approve", 0))
        )
        self.harness_admin_label.setText(harness.admin_status_text())
        self._refresh_theme_controls()
        self._refresh_settings_harness()

    def _pick_harness_workspace(self) -> None:
        current = self.harness_workspace.text().strip() or str(harness.default_workspace())
        path = QFileDialog.getExistingDirectory(self, "选择 HARNESS 工作区", current)
        if path:
            self.harness_workspace.setText(path)

    # ---- 配色 ----
    def _current_theme(self) -> str:
        return str(self.theme.currentData() or "dark")

    def _theme_changed(self, _index: int) -> None:
        self._refresh_theme_controls()

    def _refresh_theme_controls(self) -> None:
        custom = self._current_theme() == "custom"
        self.custom_color_btn.setEnabled(custom)
        effective = self._custom_colors if custom else {}
        if custom:
            p = build_custom_palette(self._custom_colors)
            swatches = "".join(
                f"<span style='background:{p[key]};'>&nbsp;&nbsp;&nbsp;&nbsp;</span> "
                for key in ("bg", "panel", "text", "accent")
            )
            self.theme_custom_preview.setText(
                f"{swatches}<span style='color:{p['muted']};'>背景 {p['bg']} · 面板 {p['panel']} · "
                f"文字 {p['text']} · 强调 {p['accent']}</span>"
            )
        else:
            text = "先在「主题」里选「自定义配色」，再点右边的按钮用调色盘挑颜色"
            self.theme_custom_preview.setText(text)
        self.custom_color_btn.setToolTip(
            "用调色盘选背景色、面板色、文字色和强调色" if custom else "选了「自定义配色」才能调"
        )
        _ = effective

    def _pick_custom_colors(self) -> None:
        if self._current_theme() != "custom":
            self._refresh_theme_controls()
            return
        app = QApplication.instance()
        previous_stylesheet = app.styleSheet() if app is not None else ""
        picker = ColorPickerDialog(self, dict(self._custom_colors))

        def preview(colors: dict[str, str]) -> None:
            # 调色盘里每改一个颜色都立刻预览整套主题；取消会还原
            apply_theme(app, "custom", self.font_size.value(), dict(colors))

        picker.colors_changed.connect(preview)
        accepted = picker.exec() == QDialog.Accepted
        if accepted:
            self._custom_colors = dict(CUSTOM_DEFAULTS)
            for key, value in picker.colors().items():
                if value:
                    self._custom_colors[key] = value
            # 预览用的临时主题不落库，等点「保存」才写进设置
            apply_theme(app, "custom", self.font_size.value(), dict(self._custom_colors))
        else:
            if app is not None:
                app.setStyleSheet(previous_stylesheet)
        picker.deleteLater()
        self._refresh_theme_controls()

    # ---- HARNESS ----
    def _refresh_settings_harness(self, *_args) -> None:
        enabled = bool(self.harness_enabled.isChecked())
        self.harness_workspace.setEnabled(enabled)
        self.harness_access_mode.setEnabled(enabled)
        mode = harness.normalize_access_mode(self.harness_access_mode.currentData())
        workspace = self.harness_workspace.text().strip() or str(harness.default_workspace())
        self.harness_access_hint.setText(
            harness.ACCESS_HINTS[mode]
            + f"\n工作区文件夹：{workspace}"
            + ("　（工作区内的读写不需要二次确认）" if mode == harness.ACCESS_WORKSPACE else "")
        )

    def _access_mode_changed(self, _index: int) -> None:
        self._refresh_settings_harness()

    def _auto_approve_toggled(self, checked: bool) -> None:
        """勾「自动允许所有工具调用」时再确认一次；点否就退回未勾选。"""
        if not checked:
            return
        if not confirm_auto_approve(self):
            self.harness_auto_approve.blockSignals(True)
            self.harness_auto_approve.setChecked(False)
            self.harness_auto_approve.blockSignals(False)
            self.harness_approve_hint.setText(
                "已取消：仍保持「每次工具调用都先弹框问你」。"
            )

    # ---- 小彩蛋：关于页里连点「制作人」那一块 5 次 ----
    def _maker_clicked(self) -> None:
        now = time.monotonic()
        if now - self._maker_last_click > 3.0:
            self._maker_clicks = 0
        self._maker_last_click = now
        self._maker_clicks += 1
        if self._maker_clicks >= 5:
            self._maker_clicks = 0
            self._open_easter_egg()

    def _open_easter_egg(self) -> None:
        dialog = EasterEggDialog(self)
        dialog.exec()

    def _profile_selected(self, index: int) -> None:
        if index < 0:
            return
        profile_id = self.profile_combo.itemData(index)
        if not profile_id:
            return
        profile = next(
            (item for item in self.profiles if item["id"] == profile_id), None
        )
        if profile:
            self._load_profile(profile)

    def _apply_preset(self, name: str) -> None:
        preset = PROVIDER_PRESETS.get(name)
        if not preset:
            return
        base, model, style = preset
        if base:
            self.base.setText(base)
            self.model.setText(model)
        if name != "自定义":
            self.set_api_style(style)

    def set_api_style(self, style: str) -> None:
        index = self.api_style.findData(api.provider_style({"api_style": style}))
        if index >= 0:
            self.api_style.setCurrentIndex(index)
        self._api_style_changed(self.api_style.currentIndex())

    def _current_api_style(self) -> str:
        return api.provider_style({"api_style": self.api_style.currentData()})

    def _api_style_changed(self, _index: int) -> None:
        style = self._current_api_style()
        self.api_style_hint.setText(API_STYLE_HINTS[style])
        if style == "anthropic":
            self.reasoning.setEnabled(False)
            self.send_thinking_off.setEnabled(False)
        else:
            self.reasoning.setEnabled(True)
            self.send_thinking_off.setEnabled(True)

    def _detect_preset(self) -> None:
        self.preset.blockSignals(True)
        matched = "自定义"
        style = self._current_api_style()
        for name, (base, model, preset_style) in PROVIDER_PRESETS.items():
            if (
                base
                and preset_style == style
                and self.base.text().strip().rstrip("/") == base.rstrip("/")
            ):
                matched = name
                break
        self.preset.setCurrentText(matched)
        self.preset.blockSignals(False)

    def _load_profile(self, profile: dict[str, Any]) -> None:
        self.current_id = int(profile["id"])
        self.name.setText(str(profile.get("name") or ""))
        self.base.setText(str(profile.get("base_url") or ""))
        self.set_api_style(api.provider_style(profile))
        self.key.setText(str(profile.get("api_key") or ""))
        self.model.setText(str(profile.get("model") or ""))
        self.max_tokens.setValue(int(profile.get("max_tokens") or 4096))
        self.temperature.setValue(float(profile.get("temperature") or 0.7))
        self.top_p.setValue(float(profile.get("top_p") or 1.0))
        self.reasoning.setCurrentText(str(profile.get("reasoning_effort") or "off"))
        self.send_thinking_off.setChecked(bool(profile.get("send_thinking_off")))
        self.timeout.setValue(int(profile.get("timeout") or 120))
        self.stream.setChecked(bool(profile.get("stream", 1)))
        self.prompt.setPlainText(str(profile.get("system_prompt") or ""))
        self._detect_preset()

    def _new_profile(self) -> None:
        if self.profile_combo.count() and self.profile_combo.itemData(0) is None:
            self.profile_combo.removeItem(0)
        self.current_id = None
        self.profile_combo.blockSignals(True)
        self.profile_combo.insertItem(0, "＋ 新配置", None)
        self.profile_combo.setCurrentIndex(0)
        self.profile_combo.blockSignals(False)
        self.preset.setCurrentText("DeepSeek")
        self.name.setText("新配置")
        self.base.setText("https://api.deepseek.com")
        self.set_api_style("openai")
        self.key.clear()
        self.model.setText("deepseek-chat")
        self.max_tokens.setValue(4096)
        self.temperature.setValue(0.7)
        self.top_p.setValue(1.0)
        self.reasoning.setCurrentText("off")
        self.send_thinking_off.setChecked(False)
        self.timeout.setValue(120)
        self.stream.setChecked(True)
        self.prompt.setPlainText("你是一个靠谱、直接、不绕弯子的助手。默认用中文回答。")
        self.name.setFocus()
        self.name.selectAll()

    def _delete_profile(self) -> None:
        if not self.current_id:
            return
        if QMessageBox.question(self, "删除", "删除这个配置档案？") != QMessageBox.Yes:
            return
        self.db.delete_profile(self.current_id)
        self._load_profiles()
        if not self.profiles:
            self.db.ensure_default_profile()
            self._load_profiles()
        else:
            self.db.set_setting("active_profile_id", self.profiles[0]["id"])

    def _profile_values(self) -> dict[str, Any]:
        return {
            "id": self.current_id,
            "name": self.name.text().strip() or "未命名配置",
            "base_url": self.base.text().strip(),
            "api_key": self.key.text().strip(),
            "model": self.model.text().strip(),
            "api_style": self._current_api_style(),
            "max_tokens": self.max_tokens.value(),
            "temperature": self.temperature.value(),
            "top_p": self.top_p.value(),
            "reasoning_effort": self.reasoning.currentText(),
            "send_thinking_off": 1 if self.send_thinking_off.isChecked() else 0,
            "timeout": self.timeout.value(),
            "stream": 1 if self.stream.isChecked() else 0,
            "system_prompt": self.prompt.toPlainText().strip(),
        }

    def _fetch_models(self) -> None:
        values = self._profile_values()
        if not values["base_url"]:
            QMessageBox.warning(self, "没有地址", "先填接口地址")
            return
        self.setCursor(Qt.WaitCursor)
        self.statusBarMessage = getattr(self, "statusBarMessage", None)

        def run() -> None:
            try:
                self.models_ready.emit(("ok", api.list_models(values)))
            except Exception as exc:
                self.models_ready.emit(("error", str(exc)))

        threading.Thread(target=run, daemon=True).start()

    def _models_loaded(self, result) -> None:
        self.unsetCursor()
        kind, value = result
        if kind == "error":
            QMessageBox.warning(self, "拉取失败", str(value))
            return
        if isinstance(value, list) and value:
            self.model.setText(str(value[0]))
            self.statusBarMessage = f"拉取到 {len(value)} 个模型，已填入第一个"

    def _import_prompt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入提示词文件",
            str(Path.home()),
            "Markdown 提示词 (*.md *.markdown);;提示词 (*.json *.txt *.yaml *.yml *.zip);;所有文件 (*.*)",
        )
        if not path:
            return
        try:
            prompt, name = extract_prompt(Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "提示词导入失败", str(exc))
            return
        self.prompt.setPlainText(prompt)
        QMessageBox.information(
            self,
            "提示词已注入",
            f"已把「{name}」写进系统提示词；保存后作为 system 消息注入，不会塞进对话上下文。",
        )

    def _export_prompt(self) -> None:
        text = self.prompt.toPlainText().strip()
        if not text:
            QMessageBox.information(self, "提示词为空", "系统提示词为空")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出提示词",
            str(Path.home() / "prompt.md"),
            "Markdown (*.md);;纯文本 (*.txt)",
        )
        if not path:
            return
        try:
            Path(path).write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        QMessageBox.information(self, "已导出", f"提示词已写入 {Path(path).name}")

    def _save(self) -> None:
        if not self.base.text().strip():
            QMessageBox.warning(self, "缺少地址", "接口地址不能为空")
            return
        try:
            profile_id = self.db.save_profile(self._profile_values())
        except sqlite3.IntegrityError:
            QMessageBox.warning(
                self,
                "档案重名",
                "已经有同名配置档案，换个名字再保存。",
            )
            return
        if self.current_id is None:
            self.current_id = profile_id
        theme_name = self._current_theme()
        access_mode = harness.normalize_access_mode(self.harness_access_mode.currentData())
        previous_mode = harness.normalize_access_mode(
            self.db.get_setting("harness_access_mode", harness.ACCESS_WORKSPACE)
        )
        if access_mode == harness.ACCESS_FULL and previous_mode != harness.ACCESS_FULL:
            if not confirm_full_access(self):
                self.harness_access_mode.blockSignals(True)
                back = self.harness_access_mode.findData(previous_mode)
                self.harness_access_mode.setCurrentIndex(back if back >= 0 else 0)
                self.harness_access_mode.blockSignals(False)
                self._refresh_settings_harness()
                QMessageBox.information(
                    self,
                    "已取消",
                    "没有开启「全部访问权限」，仍是「"
                    + harness.access_mode_label(previous_mode)
                    + "」。其他设置也还没保存，改完再点保存即可。",
                )
                return
        self.db.set_setting(
            "language", "en" if self.language.currentText() == "English" else "zh"
        )
        self.db.set_setting("theme", theme_name)
        self.db.set_setting("theme_custom", dict(self._custom_colors))
        self.db.set_setting("font_size", self.font_size.value())
        self.db.set_setting("context_limit_tokens", self.context_limit.value())
        self.db.set_setting("active_profile_id", profile_id)
        self.db.set_setting("auto_retry", 1 if self.auto_retry.isChecked() else 0)
        self.db.set_setting("retry_count", self.retry_count.value())
        self.db.set_setting("retry_delay", self.retry_delay.value())
        self.db.set_setting("harness_enabled", 1 if self.harness_enabled.isChecked() else 0)
        self.db.set_setting("harness_workspace", self.harness_workspace.text().strip())
        self.db.set_setting("harness_access_mode", access_mode)
        self.db.set_setting("harness_max_rounds", self.harness_max_rounds.value())
        self.db.set_setting(
            "harness_auto_approve", 1 if self.harness_auto_approve.isChecked() else 0
        )
        self.accept()

    def reject(self) -> None:
        # 调色盘是实时预览的；点取消或关窗口时把主题还原回打开设置前的样子
        try:
            apply_theme(
                QApplication.instance(),
                str(self.db.get_setting("theme", "dark")),
                int(self.db.get_setting("font_size", 10)),
                self.db.get_setting("theme_custom", {}) or {},
            )
            window = self.parent()
            if isinstance(window, MainWindow):
                window.refresh_chrome()
        except Exception:
            pass
        super().reject()



class SearchDialog(QDialog):
    def __init__(self, parent: MainWindow):
        super().__init__(parent)
        self.parent = parent
        self.setWindowTitle("搜索消息")
        self.resize(720, 520)
        root = QVBoxLayout(self)
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("搜索所有会话里的消息…")
        self.query.returnPressed.connect(self.run_search)
        row.addWidget(self.query, 1)
        button = QPushButton("搜索")
        button.setObjectName("Primary")
        button.clicked.connect(self.run_search)
        row.addWidget(button)
        root.addLayout(row)
        self.results = QListWidget()
        self.results.itemDoubleClicked.connect(self._open)
        root.addWidget(self.results, 1)
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        root.addWidget(self.status)
        translate_qt_tree(self)

    def run_search(self) -> None:
        query = self.query.text().strip()
        self.results.clear()
        if not query:
            return
        rows = self.parent.db.search(query, 100)
        for row in rows:
            text = f"{row['session_title']}  ·  {row['snippet']}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, row["session_id"])
            self.results.addItem(item)
        self.status.setText(f"找到 {len(rows)} 条")

    def _open(self, item: QListWidgetItem) -> None:
        self.parent.open_session(int(item.data(Qt.UserRole)))
        self.accept()



class UsageDialog(QDialog):
    def __init__(self, parent: MainWindow):
        super().__init__(parent)
        self.setWindowTitle("用量统计")
        self.resize(560, 420)
        root = QVBoxLayout(self)
        summary = parent.db.usage_summary()
        for label, value in (
            ("总 tokens", f"{summary['total']:,}"),
            ("请求数", f"{summary['requests']:,}"),
            ("输入 / 输出", f"{summary['prompt']:,} / {summary['completion']:,}"),
        ):
            line = QLabel(f"{label}：{value}")
            line.setObjectName("Title")
            root.addWidget(line)
        models = " · ".join(
            f"{name} {value:,}"
            for name, value in sorted(
                summary["by_model"].items(), key=lambda pair: pair[1], reverse=True
            )
        )
        if models:
            model_label = QLabel("按模型：" + models)
            model_label.setWordWrap(True)
            model_label.setObjectName("Muted")
            root.addWidget(model_label)
        root.addStretch(1)
        translate_qt_tree(self)



class CommandPalette(QDialog):
    def __init__(self, parent: MainWindow):
        super().__init__(parent)
        self.parent = parent
        self.setWindowTitle("命令面板")
        self.resize(560, 430)
        root = QVBoxLayout(self)
        self.query = QLineEdit()
        self.query.setPlaceholderText("输入命令、会话名或模型…")
        root.addWidget(self.query)
        self.list = QListWidget()
        self.list.itemActivated.connect(self._run)
        self.list.itemClicked.connect(self._run)
        root.addWidget(self.list, 1)
        self.items: list[tuple[str, Any]] = []
        self._collect()
        self.query.textChanged.connect(self._filter)
        self.query.returnPressed.connect(self._run_current)
        self._filter("")
        self.query.setFocus()
        translate_qt_tree(self)

    def _collect(self) -> None:
        for label, slot in (
            ("新建对话", self.parent.new_chat),
            ("搜索消息", self.parent.open_search),
            ("用量统计", self.parent.open_usage),
            ("导入对话", self.parent.import_dialog),
            ("导出当前对话", self.parent.export_dialog),
            ("导出全部会话", self.parent.export_all),
            ("媒体生成", self.parent.open_media),
            ("工具箱", self.parent.open_tools),
            ("聊天记录编辑器", self.parent.open_editor),
            ("设置", self.parent.open_settings),
            ("开发控制台", self.parent.toggle_console),
        ):
            self.items.append((label, slot))
        for profile in self.parent.db.list_profiles():
            self.items.append(
                (
                    "切换配置 · " + str(profile["name"]),
                    lambda pid=profile["id"]: self._activate_profile(pid),
                )
            )
        for session in self.parent.db.list_sessions()[:30]:
            self.items.append(
                (
                    "打开会话 · " + str(session["title"]),
                    lambda sid=session["id"]: self.parent.open_session(sid),
                )
            )

    def _activate_profile(self, profile_id: int) -> None:
        self.parent.active_profile_id = int(profile_id)
        self.parent.db.set_setting("active_profile_id", profile_id)
        self.parent.refresh_profiles()

    def _filter(self, text: str) -> None:
        needle = text.strip().lower()
        self.list.clear()
        self.filtered: list[tuple[str, Any]] = [
            item for item in self.items if not needle or needle in item[0].lower()
        ]
        for label, _slot in self.filtered:
            self.list.addItem(label)
        if self.filtered:
            self.list.setCurrentRow(0)

    def _run_current(self) -> None:
        current = self.list.currentItem()
        if current:
            self._run(current)

    def _run(self, item: QListWidgetItem) -> None:
        index = self.list.row(item)
        if 0 <= index < len(self.filtered):
            self.accept()
            self.filtered[index][1]()
