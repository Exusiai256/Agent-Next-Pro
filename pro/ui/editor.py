"""块式聊天记录编辑器

专有兼容格式按块编辑；Start / End / 轮次号是固定块，不给改
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import transcript
from ..i18n import translate_qt_tree
from .theme import palette

WARNING = "如果不是必须需要或聊天记录出现问题请勿使用"
FIXED_MARKERS = {"start", "end"}
SYSTEM_LEVEL_KEYS = {"system", "error"}
_OPEN = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\{\s*[\[{]?\s*\(\s*$")
_TAIL = re.compile(r"^\s*\{\s*[\[{]?\s*\(\s*$")
_INLINE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\{\s*[\[{]?\s*\((.*)\)\]\}\s*$"
)
_CLOSE = re.compile(r"^\s*\)\]\}\s*$")
_TURN = re.compile(r"^\s*\d+(?:-\d+)*\s*$")
_BARE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*$")
_TERMINATOR = re.compile(r"\\*\s*\)\]\}\s*")


@dataclass
class Block:
    kind: str
    key: str = ""
    value: str = ""
    fixed: bool = False

    def text(self) -> str:
        if self.kind == "marker":
            return self.value
        if self.kind == "inline":
            return f"{self.key}{{[({self.value})]}}"
        return f"{self.key}{{[( ... )]}}"


def _escape(value: str) -> str:
    lines = str(value).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join("\\" + line if _TERMINATOR.fullmatch(line) else line for line in lines)


def _unescape(value: str) -> str:
    lines = value.split("\n")
    return "\n".join(line[1:] if line.startswith("\\") and _TERMINATOR.fullmatch(line[1:]) else line for line in lines)


def parse_blocks(text: str) -> list[Block]:
    blocks: list[Block] = []
    key: str | None = None
    pending: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal key
        if key is None:
            return
        fixed = key.lower() in ("start", "end", "turn") or key.lower() in SYSTEM_LEVEL_KEYS
        blocks.append(Block("block", key, _unescape("\n".join(buffer).strip("\n")), fixed))
        key = None

    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if key is not None:
            if _CLOSE.match(line):
                flush()
            elif line.startswith("\\") and _TERMINATOR.fullmatch(line[1:]):
                buffer.append(line[1:])
            else:
                buffer.append(line)
            continue
        if not line.strip():
            continue
        if _TURN.match(line):
            blocks.append(Block("marker", value=line.strip(), fixed=True))
            continue
        if line.strip().lower() in FIXED_MARKERS:
            blocks.append(Block("marker", value=line.strip(), fixed=True))
            continue
        if pending:
            if _TAIL.match(line):
                key = pending
                pending = None
                buffer = []
                continue
            pending = None
        inline = _INLINE.match(line)
        if inline:
            key_lower = inline.group(1).lower()
            blocks.append(
                Block(
                    "inline",
                    inline.group(1),
                    inline.group(2).strip(),
                    fixed=key_lower in SYSTEM_LEVEL_KEYS,
                )
            )
            continue
        opener = _OPEN.match(line)
        if opener:
            key = opener.group(1)
            buffer = []
            continue
        bare = _BARE.match(line)
        if bare:
            pending = bare.group(1)
    if key is not None:
        raise ValueError(f"块 {key} 没有结束符")
    return blocks


def serialize_blocks(blocks: list[Block]) -> str:
    lines = []
    for block in blocks:
        if block.kind == "marker":
            lines.append(block.value)
        elif block.kind == "inline":
            value = _escape(block.value)
            if "\n" in value:
                lines.extend([f"{block.key}{{[( ", value, ")]}"])
            else:
                lines.append(f"{block.key}{{[({value})]}}")
        else:
            lines.extend([f"{block.key}{{[( ", _escape(block.value), ")]}"])
    return "\n".join(lines) + "\n"


def messages_to_blocks(
    title: str, messages: list[dict], prompt: str = ""
) -> list[Block]:
    blocks = [
        Block("inline", "title", title),
        Block("inline", "API", ""),
        Block("inline", "version", "Universal"),
    ]
    if prompt.strip():
        blocks.append(Block("block", "Prompt", prompt.strip()))
    blocks.append(Block("marker", value="Start", fixed=True))
    turn = 0
    for message in messages:
        role = message.get("role")
        if role == "user":
            turn += 1
            blocks.append(Block("marker", value=str(turn), fixed=True))
            blocks.append(Block("block", "user", str(message.get("content") or "")))
        elif role == "assistant":
            reasoning = str(message.get("reasoning") or "")
            content = str(message.get("content") or "")
            error = str(message.get("error") or "")
            if reasoning:
                blocks.append(Block("block", "AIthinking", reasoning))
            if content:
                blocks.append(Block("block", "AImaintext", content))
            if error:
                blocks.append(Block("block", "error", error))
    blocks.append(Block("marker", value="End", fixed=True))
    return blocks


def blocks_to_messages(blocks: list[Block]) -> tuple[str, list[dict], str]:
    title = ""
    prompt = ""
    turns: list[dict] = []
    current: dict | None = None
    for block in blocks:
        if block.kind == "marker":
            if block.value.strip().lower() not in ("start", "end"):
                current = None
            continue
        key = block.key.lower()
        if key == "title":
            title = block.value
            continue
        if key in ("prompt", "systemprompt"):
            prompt = block.value
            continue
        if key == "user":
            current = {"user": block.value, "thinking": "", "main": "", "error": ""}
            turns.append(current)
        elif current is not None:
            if key == "aithinking":
                current["thinking"] = block.value
            elif key in ("aimaintext", "aitext", "assistant"):
                current["main"] = block.value
            elif key == "error":
                current["error"] = block.value
    result: list[dict] = []
    for item in turns:
        result.append({"role": "user", "content": item["user"]})
        if item["main"] or item["thinking"] or item["error"]:
            entry = {
                "role": "assistant",
                "content": item["main"]
                or (f"[请求错误]\n{item['error']}" if item["error"] else ""),
                "reasoning": item["thinking"],
            }
            if item["error"]:
                entry["error"] = item["error"]
            result.append(entry)
    return title, result, prompt


class BlockCard(QFrame):
    def __init__(self, block: Block, on_delete, parent=None):
        super().__init__(parent)
        p = palette(getattr(parent, "theme_name", "dark"))
        self.block = block
        self.setStyleSheet(
            f"BlockCard {{ background: {p['panel']}; border: 1px solid {p['border']}; "
            f"border-radius: 5px; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(7, 4, 7, 4)
        layout.setSpacing(3)
        head = QHBoxLayout()
        is_system = block.key.lower() in SYSTEM_LEVEL_KEYS
        label = QLabel(
            "系统级" if is_system else (block.key if block.kind != "marker" else "固定")
        )
        label.setStyleSheet(f"color:{p['accent']};font-weight:600;font-size:9pt;")
        head.addWidget(label)
        if block.fixed:
            tag = QLabel("不可编辑")
            tag.setStyleSheet(f"color:{p['faint']};font-size:8pt;")
            head.addWidget(tag)
        head.addStretch(1)
        if not block.fixed:
            delete = QPushButton("×")
            delete.setFlat(True)
            delete.setToolTip("删除这个块")
            delete.clicked.connect(lambda: on_delete(self))
            head.addWidget(delete)
        layout.addLayout(head)
        self.editor = QPlainTextEdit()
        self.editor.setPlainText(block.value)
        self.editor.setReadOnly(block.fixed)
        self.editor.setFixedHeight(30 if block.kind == "inline" else 58)
        if block.fixed:
            self.editor.setStyleSheet(
                f"color:{p['faint']};background:{p['panel2']};border:none;font-size:9pt;"
            )
        else:
            self.editor.setStyleSheet(
                f"background:{p['panel2']};color:{p['text']};"
                f"border:1px solid {p['border']};font-size:9pt;"
            )
        self.editor.textChanged.connect(self._changed)
        layout.addWidget(self.editor)

    def _changed(self) -> None:
        self.block.value = self.editor.toPlainText()


class EditorDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent = parent
        self.theme_name = getattr(parent, "theme_name", "dark")
        self.db = getattr(parent, "db", None)
        self.session_id: int | None = None
        self.blocks: list[Block] = []
        self.path: Path | None = None
        self.setWindowTitle("Agent Next Pro · 聊天记录编辑器")
        self.resize(940, 760)
        self._build()
        self._show_empty()
        translate_qt_tree(self)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        warning = QLabel(WARNING)
        warning.setWordWrap(True)
        warning.setStyleSheet(
            "background:#4a3a20;color:#f3d49a;padding:10px;border-radius:6px;font-weight:600;"
        )
        root.addWidget(warning)
        top = QHBoxLayout()
        for text, slot in (
            ("打开文件", self.open_file),
            ("保存", self.save_file),
            ("另存为", self.save_as),
            ("读取当前对话", self.load_current),
            ("保存到数据库", self.save_database),
        ):
            button = QPushButton(text)
            button.clicked.connect(slot)
            top.addWidget(button)
        top.addStretch(1)
        self.add_kind = QComboBox()
        self.add_kind.addItems(["user", "AIthinking", "AImaintext"])
        top.addWidget(QLabel("新增块"))
        top.addWidget(self.add_kind)
        add = QPushButton("添加")
        add.clicked.connect(self.add_block)
        top.addWidget(add)
        root.addLayout(top)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.container = QWidget()
        self.layout = QVBoxLayout(self.container)
        self.scroll.setWidget(self.container)
        root.addWidget(self.scroll, 1)
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        root.addWidget(self.status)

    def _show_empty(self) -> None:
        self._clear()
        label = QLabel("打开一份 .ant / 高兼容 .json 聊天记录开始编辑")
        label.setAlignment(Qt.AlignCenter)
        label.setObjectName("Muted")
        self.layout.addWidget(label)

    def _clear(self) -> None:
        while self.layout.count():
            item = self.layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _rebuild(self) -> None:
        self._clear()
        if not self.blocks:
            self._show_empty()
            return
        for block in self.blocks:
            self.layout.addWidget(BlockCard(block, self._delete_block, self))
        self.layout.addStretch(1)

    def _delete_block(self, card: BlockCard) -> None:
        if card.block in self.blocks and not card.block.fixed:
            self.blocks.remove(card.block)
            self._rebuild()

    def add_block(self) -> None:
        end_index = next(
            (
                index
                for index, block in enumerate(self.blocks)
                if block.kind == "marker" and block.value.strip().lower() == "end"
            ),
            len(self.blocks),
        )
        self.blocks.insert(
            end_index, Block("block", self.add_kind.currentText(), "")
        )
        self._rebuild()

    def load_current(self) -> None:
        if self.db is None or self.parent is None:
            QMessageBox.information(self, "没有数据库", "只有 Pro 主窗口里能读取数据库会话")
            return
        tab = self.parent.tabs.currentWidget()
        if not hasattr(tab, "session_id"):
            QMessageBox.information(self, "没有对话", "先打开一个对话")
            return
        self.session_id = int(tab.session_id)
        session = self.db.get_session(self.session_id) or {}
        messages = self.db.messages(self.session_id)
        self.blocks = messages_to_blocks(
            str(session.get("title") or "未命名"),
            messages,
            str(session.get("system_prompt") or ""),
        )
        self.path = None
        self._rebuild()
        self.status.setText(f"已读取数据库会话 · {len(self.blocks)} 个块")

    def save_database(self) -> None:
        if self.db is None or self.session_id is None:
            QMessageBox.information(self, "没有会话", "先点「读取当前对话」")
            return
        title, messages, prompt = blocks_to_messages(self.blocks)
        if not messages:
            QMessageBox.warning(self, "不能保存", "至少保留一条 user / assistant 消息")
            return
        self.db.delete_messages_from_position(self.session_id, 0)
        for message in messages:
            self.db.add_message(
                self.session_id,
                message.get("role", "user"),
                message.get("content", ""),
                reasoning=message.get("reasoning", ""),
            )
        self.db.rename_session(self.session_id, title or "未命名")
        if prompt.strip():
            self.db.set_session_prompt(self.session_id, prompt.strip())
        if self.parent is not None:
            self.parent.refresh_sessions()
            tab = self.parent.tabs.currentWidget()
            if hasattr(tab, "session_id") and int(tab.session_id) == self.session_id:
                tab.reload()
        self.status.setText(f"已写回数据库 · {len(messages)} 条消息")

    def open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "打开聊天记录", str(Path.home()), "聊天记录 (*.ant *.json *.txt);;所有文件 (*.*)"
        )
        if not path:
            return
        try:
            raw = Path(path).read_text(encoding="utf-8-sig", errors="replace")
            if raw.lstrip().startswith("{"):
                title, messages, _, _ = transcript.load_conversation(Path(path))
                raw = transcript.render_ant(title, messages)
            self.blocks = parse_blocks(raw)
        except Exception as exc:
            QMessageBox.warning(self, "打开失败", str(exc))
            return
        self.path = Path(path)
        self._rebuild()
        self.status.setText(f"已打开 {self.path.name} · {len(self.blocks)} 个块")

    def save_file(self) -> None:
        if self.path is None:
            self.save_as()
            return
        self._write(self.path)

    def save_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "保存聊天记录",
            str(Path.home() / "edited.ant"),
            "专有兼容格式 (*.ant);;所有文件 (*.*)",
        )
        if not path:
            return
        self.path = Path(path)
        self._write(self.path)

    def _write(self, path: Path) -> None:
        try:
            path.write_text(serialize_blocks(self.blocks), encoding="utf-8")
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self.status.setText(f"已保存 {path.name} · {len(self.blocks)} 个块")
