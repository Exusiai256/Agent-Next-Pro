"""Pro 自带的小工具

不依赖外部命令，随开随用。

工具箱采用「左边工具列表 + 右边工作区」的布局：
每个工具都有名字、一句话说明和输入/输出示例，点一下就能用。
"""

from __future__ import annotations

import base64
import csv
import hashlib
import html
import io
import json
import mimetypes
import random
import re
import string
import urllib.parse
import uuid
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .. import tavern
from ..i18n import t, translate_qt_tree
from .theme import palette


TOOLS = [
    "JSON 格式化",
    "JSON 压缩",
    "JSON → CSV",
    "CSV → JSON",
    "Base64 编码",
    "Base64 解码",
    "URL 编码",
    "URL 解码",
    "HTML 转义",
    "HTML 反转义",
    "时间戳 → 日期",
    "日期 → 时间戳",
    "MD5",
    "SHA-256",
    "Token 估算",
    "UUID v4",
    "随机密码",
    "URL 解析",
    "JWT 解码",
    "文本统计",
    "图片转 JSON",
    "酒馆角色卡提取",
    "酒馆聊天 JSON 提取",
]

# 工具箱分组：左侧按组列出全部工具，顺序即界面显示顺序
TOOL_GROUPS: list[tuple[str, list[str]]] = [
    (
        "文本与数据",
        ["JSON 格式化", "JSON 压缩", "JSON → CSV", "CSV → JSON", "文本统计", "Token 估算"],
    ),
    (
        "编码与解析",
        ["Base64 编码", "Base64 解码", "URL 编码", "URL 解码", "HTML 转义", "HTML 反转义", "URL 解析", "JWT 解码"],
    ),
    (
        "哈希与生成",
        ["MD5", "SHA-256", "UUID v4", "随机密码", "时间戳 → 日期", "日期 → 时间戳"],
    ),
    (
        "图片与酒馆",
        ["图片转 JSON", "酒馆角色卡提取", "酒馆聊天 JSON 提取"],
    ),
]

GROUP_HINTS: dict[str, str] = {
    "文本与数据": "整理、转换、统计文本和 JSON",
    "编码与解析": "Base64、URL、HTML、JWT 互转与拆解",
    "哈希与生成": "摘要、随机串和时间戳",
    "图片与酒馆": "图片 JSON 与 SillyTavern 数据",
}

FEATURE_GROUP_LABEL = "Pro 功能"

# 每个工具一句话说明（显示在工具名下面，省得猜）
TOOL_HELP: dict[str, str] = {
    "JSON 格式化": "把压缩成一行的 JSON 展开成带缩进、方便阅读的格式。",
    "JSON 压缩": "去掉空白和换行，把 JSON 压成一行，省空间也省 Token。",
    "JSON → CSV": "把一个对象数组转成 CSV 表格文本（第一行是表头）。",
    "CSV → JSON": "把 CSV 文本（第一行是表头）转成对象数组形式的 JSON。",
    "文本统计": "统计字符数、行数、词块数，并粗估 Token 数。",
    "Token 估算": "粗估这段文字大约占多少 Token（不是计费值）。",
    "Base64 编码": "把文本按 UTF-8 编码成 Base64 字符串。",
    "Base64 解码": "把 Base64 字符串还原成文本，无法解码的字节会替换掉。",
    "URL 编码": "对 URL 里的保留字符做百分号编码，适合拼查询参数。",
    "URL 解码": "把百分号编码还原成可读文本。",
    "HTML 转义": "把 < > & 引号等转成 HTML 实体，防止标签被当成代码。",
    "HTML 反转义": "把 HTML 实体还原成正常字符。",
    "URL 解析": "拆出 scheme、host、path、query、fragment 几个部分。",
    "JWT 解码": "解码 JWT 的 header 和 payload（只解码，不校验签名）。",
    "MD5": "计算文本的 MD5 摘要（32 位十六进制）。",
    "SHA-256": "计算文本的 SHA-256 摘要（64 位十六进制）。",
    "UUID v4": "生成一个随机的 UUID v4，不需要输入内容。",
    "随机密码": "生成 24 位随机密码，大小写字母、数字和符号混合。",
    "时间戳 → 日期": "输入秒级或毫秒级时间戳，输出本地时区的 ISO 日期时间。",
    "日期 → 时间戳": "输入 ISO 日期时间（如 2025-01-01 08:00:00），输出秒级时间戳。",
    "图片转 JSON": "粘贴图片路径、Base64 或 data:image/... 文本，输出图片 JSON。",
    "酒馆角色卡提取": "粘贴 SillyTavern 角色卡 JSON，提取成 Markdown 文本。",
    "酒馆聊天 JSON 提取": "粘贴酒馆聊天 JSON 或 JSONL，提取成可读的对话记录。",
}

# 输入框提示：给每个工具一个真实的例子，不用对着空框发呆
TOOL_PLACEHOLDERS: dict[str, str] = {
    "JSON 格式化": '粘贴 JSON，例如 {"name":"Agent Next","ok":true}',
    "JSON 压缩": '粘贴 JSON，例如 { "name": "Agent Next", "ok": true }',
    "JSON → CSV": '粘贴对象数组，例如 [{"name":"小明","age":18},{"name":"小红","age":17}]',
    "CSV → JSON": "粘贴 CSV，第一行是表头：\nname,age\n小明,18\n小红,17",
    "文本统计": "粘贴或输入要统计的文本",
    "Token 估算": "粘贴要估算 Token 的文字",
    "Base64 编码": "输入要编码的文本，例如 hello world",
    "Base64 解码": "粘贴 Base64，例如 QWdlbnQgTmV4dCBQcm8g5bel5YW3566x",
    "URL 编码": "输入要编码的文字或链接",
    "URL 解码": "粘贴含 %XX 的文本，例如 https%3A%2F%2Ffucu.be",
    "HTML 转义": '输入含标签的文本，例如 <b>hello</b> & "hi"',
    "HTML 反转义": "粘贴 HTML 实体，例如 &lt;b&gt;hello&lt;/b&gt;",
    "URL 解析": "粘贴完整链接，例如 https://example.com/path?a=1#top",
    "JWT 解码": "粘贴 JWT（三段用点分隔），只解码不看签名",
    "MD5": "输入要计算 MD5 的文本",
    "SHA-256": "输入要计算 SHA-256 的文本",
    "UUID v4": "不需要输入，直接点「执行」",
    "随机密码": "不需要输入，直接点「执行」",
    "时间戳 → 日期": "输入时间戳，例如 1735689600 或 1735689600000",
    "日期 → 时间戳": "例如 2025-01-01 08:00:00 或 2025-01-01T08:00:00+08:00",
    "图片转 JSON": "粘贴图片路径、Base64 或 data:image/... 文本（不是文件选择框）",
    "酒馆角色卡提取": '粘贴角色卡 JSON，例如 {"name":"爱丽丝","description":"可靠的助手"}',
    "酒馆聊天 JSON 提取": '粘贴酒馆聊天 JSON 或 JSONL，例如 {"messages":[{"name":"小明","mes":"你好"}]}',
}

# 输入框为空时点「执行」自动填入的示例（生成类工具不需要示例）
TOOL_SAMPLES: dict[str, str] = {
    "JSON 格式化": '{"name":"Agent Next","version":"Pro","ok":true,"tags":["chat","tools"]}',
    "JSON 压缩": '{ "name": "Agent Next", "version": "Pro", "ok": true }',
    "JSON → CSV": '[{"name":"小明","age":18},{"name":"小红","age":17}]',
    "CSV → JSON": "name,age\n小明,18\n小红,17",
    "文本统计": "Agent Next Pro 让日常的小转换随手就能完成。",
    "Token 估算": "Agent Next Pro 让日常的小转换随手就能完成。",
    "Base64 编码": "hello world",
    "Base64 解码": "QWdlbnQgTmV4dCBQcm8g5bel5YW3566x",
    "URL 编码": "https://fucu.be/?q=Agent Next&lang=中文",
    "URL 解码": "https%3A%2F%2Ffucu.be%2F%3Fq%3DAgent%2BNext",
    "HTML 转义": '<b>hello</b> & "hi"',
    "HTML 反转义": "&lt;b&gt;hello&lt;/b&gt; &amp; &quot;hi&quot;",
    "URL 解析": "https://example.com:8080/path/to?name=agent&lang=zh#top",
    "JWT 解码": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkFnZW50IE5leHQiLCJpYXQiOjE3MzU2ODk2MDB9.demo-signature",
    "MD5": "hello",
    "SHA-256": "hello",
    "时间戳 → 日期": "1735689600",
    "日期 → 时间戳": "2025-01-01 08:00:00",
    "图片转 JSON": "tests/icon.png",
    "酒馆角色卡提取": '{"name":"爱丽丝","description":"一位可靠的助手。","personality":"冷静、耐心","first_mes":"你好，我是爱丽丝。"}',
    "酒馆聊天 JSON 提取": '{"messages":[{"name":"小明","mes":"你好"},{"name":"爱丽丝","mes":"你好呀，需要我帮你做什么？"}]}',
}

# 收进工具箱的 Pro 功能（原来占着侧边栏一排按钮）
FEATURES: list[tuple[str, str, str]] = [
    ("media", "媒体生成", "文生图、图生图、文生视频、图生视频"),
    ("usage", "用量统计", "总 Token、请求数、按模型统计"),
    ("import", "导入对话", "从 .ant / .json / .jsonl / .txt 导入会话"),
    ("editor", "聊天记录编辑器", "按块修改 .ant 文件或当前会话，记录坏了再用"),
]


def estimate_tokens(text: str) -> int:
    cjk = len(re.findall(r"[\u3400-\u9fff]", text))
    other = max(0, len(text) - cjk)
    return max(1, int(cjk * 1.05 + other / 4))


def run_tool(name: str, text: str) -> str:
    if name == "JSON 格式化":
        return json.dumps(json.loads(text), ensure_ascii=False, indent=2)
    if name == "JSON 压缩":
        return json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":"))
    if name == "Base64 编码":
        return base64.b64encode(text.encode("utf-8")).decode("ascii")
    if name == "Base64 解码":
        return base64.b64decode(text.strip()).decode("utf-8", "replace")
    if name == "URL 编码":
        return urllib.parse.quote(text, safe="")
    if name == "URL 解码":
        return urllib.parse.unquote(text)
    if name == "HTML 转义":
        return html.escape(text)
    if name == "HTML 反转义":
        return html.unescape(text)
    if name == "时间戳 → 日期":
        value = float(text.strip())
        if value > 10_000_000_000:
            value /= 1000
        return datetime.fromtimestamp(value).astimezone().isoformat(timespec="seconds")
    if name == "日期 → 时间戳":
        value = datetime.fromisoformat(text.strip())
        return str(int(value.timestamp()))
    if name == "MD5":
        return hashlib.md5(text.encode("utf-8")).hexdigest()
    if name == "SHA-256":
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
    if name == "Token 估算":
        return f"约 {estimate_tokens(text):,} tokens（粗估，不是计费值）"
    if name == "UUID v4":
        return str(uuid.uuid4())
    if name == "随机密码":
        alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
        return "".join(random.SystemRandom().choice(alphabet) for _ in range(24))
    if name == "URL 解析":
        parts = urllib.parse.urlsplit(text.strip())
        return "\n".join(
            [
                f"scheme: {parts.scheme}",
                f"host: {parts.netloc}",
                f"path: {parts.path}",
                f"query: {parts.query}",
                f"fragment: {parts.fragment}",
            ]
        )
    if name == "JWT 解码":
        segments = text.strip().split(".")
        if len(segments) < 2:
            raise ValueError("不是三段式 JWT")
        decoded = {}
        for label, segment in (("header", segments[0]), ("payload", segments[1])):
            padded = segment + "=" * (-len(segment) % 4)
            decoded[label] = json.loads(base64.urlsafe_b64decode(padded))
        return json.dumps(decoded, ensure_ascii=False, indent=2)
    if name == "文本统计":
        lines = text.count("\n") + (1 if text else 0)
        words = len(re.findall(r"\S+", text))
        return (
            f"字符：{len(text):,}\n行数：{lines:,}\n词块：{words:,}\n"
            f"约 tokens：{estimate_tokens(text):,}"
        )
    if name == "JSON → CSV":
        data = json.loads(text)
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise ValueError("需要一个对象数组")
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=list(data[0].keys()))
        writer.writeheader()
        writer.writerows(data)
        return output.getvalue()
    if name == "CSV → JSON":
        reader = csv.DictReader(io.StringIO(text))
        return json.dumps(list(reader), ensure_ascii=False, indent=2)
    if name == "图片转 JSON":
        value = text.strip()
        name_hint = "pasted-image"
        if value.startswith("data:image/"):
            data_url = value
            mime = value[5:].split(";", 1)[0]
        else:
            path = Path(value) if len(value) < 240 and "\n" not in value else None
            if path is not None and path.exists() and path.is_file():
                data = path.read_bytes()
                name_hint = path.name
                mime = mimetypes.guess_type(path.name)[0] or "image/png"
            else:
                data = base64.b64decode(value)
                mime = "image/png"
            data_url = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
        return json.dumps(
            {
                "kind": "image",
                "name": name_hint,
                "mime": mime,
                "data_url": data_url,
            },
            ensure_ascii=False,
            indent=2,
        )
    if name == "酒馆角色卡提取":
        return tavern.character_markdown(json.loads(text))
    if name == "酒馆聊天 JSON 提取":
        text_stripped = text.strip()
        try:
            data = json.loads(text_stripped)
            messages = tavern.chat_messages(data)
        except json.JSONDecodeError:
            messages = tavern.parse_chat_jsonl(text_stripped)
        return tavern.chat_markdown(messages)
    return ""


def group_of(tool: str) -> str:
    for group, items in TOOL_GROUPS:
        if tool in items:
            return group
    return ""


class FeatureCard(QFrame):
    """工具箱里的 Pro 功能卡片：整张卡片都能点，不只是标题那几个字。"""

    clicked = Signal()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            event.accept()
            self.clicked.emit()
            return
        super().mouseReleaseEvent(event)


class ToolsDialog(QDialog):
    """工具箱：左边是所有工具（按组分好），右边是当前工具；Pro 功能单独放在顶部。"""

    feature_requested = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Agent Next Pro · 工具箱")
        self.resize(960, 640)
        self._parent = parent
        self._current_tool = TOOLS[0]
        self._current_group = ""
        p = palette(getattr(parent, "theme_name", "dark"), getattr(parent, "theme_custom", None))
        self.palette = p
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(6)

        # ---------------- 左侧：Pro 功能 + 工具列表 ----------------
        left = QFrame()
        left.setObjectName("ToolSide")
        left.setMinimumWidth(240)
        left.setMaximumWidth(280)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(8)

        feature_title = QLabel("Pro 功能")
        feature_title.setObjectName("ToolSideTitle")
        left_layout.addWidget(feature_title)
        self.feature_buttons: dict[str, QPushButton] = {}
        self.feature_cards: dict[str, FeatureCard] = {}
        for index, (key, title, hint) in enumerate(FEATURES):
            card = FeatureCard()
            card.setObjectName("ToolFeatureCard")
            card.setCursor(Qt.PointingHandCursor)
            card.setAttribute(Qt.WA_Hover, True)
            card.setToolTip(hint)
            card.clicked.connect(lambda k=key: self._open_feature(k))
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(10, 7, 10, 7)
            card_layout.setSpacing(2)
            button = QPushButton(title)
            button.setObjectName("ToolFeatureButton")
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setToolTip(hint)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda checked=False, k=key: self._open_feature(k))
            card_layout.addWidget(button)
            hint_label = QLabel(hint)
            hint_label.setObjectName("ToolFeatureHint")
            hint_label.setWordWrap(True)
            hint_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            card_layout.addWidget(hint_label)
            left_layout.addWidget(card)
            self.feature_buttons[key] = button
            self.feature_cards[key] = card

        divider = QFrame()
        divider.setObjectName("ToolDivider")
        divider.setFixedHeight(1)
        left_layout.addWidget(divider)

        tools_title = QLabel("小工具")
        tools_title.setObjectName("ToolSideTitle")
        left_layout.addWidget(tools_title)

        self.tool_list = QListWidget()
        self.tool_list.setObjectName("ToolList")
        self.tool_list.setFrameShape(QFrame.NoFrame)
        self.tool_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tool_list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.tool_list.setFocusPolicy(Qt.NoFocus)
        self.tool_list.setStyleSheet(
            f"QListWidget#ToolList {{ background: transparent; border: none; outline: 0; padding: 0; }}"
            f"QListWidget#ToolList::item {{ padding: 6px 8px; border-radius: 6px; color: {p['text']}; }}"
            f"QListWidget#ToolList::item:hover {{ background: {p['panel2']}; }}"
            f"QListWidget#ToolList::item:selected {{ background: {p['accent']}; color: {p['on_accent']}; }}"
        )
        self.tool_items: dict[str, QListWidgetItem] = {}
        for group, items in TOOL_GROUPS:
            header = QListWidgetItem(group)
            header.setFlags(Qt.NoItemFlags)
            header.setData(Qt.UserRole, "")
            header.setForeground(Qt.GlobalColor.gray)
            font = header.font()
            font.setBold(True)
            font.setPointSizeF(max(7.5, font.pointSizeF() - 0.5))
            header.setFont(font)
            header.setToolTip(GROUP_HINTS.get(group, ""))
            self.tool_list.addItem(header)
            for tool in items:
                item = QListWidgetItem(tool)
                item.setData(Qt.UserRole, tool)
                item.setToolTip(TOOL_HELP.get(tool, ""))
                self.tool_list.addItem(item)
                self.tool_items[tool] = item
        self.tool_list.currentItemChanged.connect(self._tool_row_changed)
        left_layout.addWidget(self.tool_list, 1)
        splitter.addWidget(left)

        # ---------------- 右侧：当前工具的工作区 ----------------
        right = QFrame()
        right.setObjectName("ToolWork")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(16, 14, 16, 14)
        right_layout.setSpacing(8)

        self.group_label = QLabel("")
        self.group_label.setObjectName("ToolGroupLabel")
        right_layout.addWidget(self.group_label)
        self.tool_title = QLabel("")
        self.tool_title.setObjectName("ToolTitle")
        right_layout.addWidget(self.tool_title)
        self.help_label = QLabel("")
        self.help_label.setObjectName("Muted")
        self.help_label.setWordWrap(True)
        right_layout.addWidget(self.help_label)
        right_layout.addSpacing(2)

        io_row = QHBoxLayout()
        io_row.setSpacing(12)
        io_row.addWidget(self._make_io_column("输入", "source"), 1)
        io_row.addWidget(self._make_arrow(), 0)
        io_row.addWidget(self._make_io_column("结果", "output"), 1)
        right_layout.addLayout(io_row, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.run_btn = QPushButton("执行")
        self.run_btn.setObjectName("Primary")
        self.run_btn.setToolTip("Ctrl+Enter")
        self.run_btn.setMinimumWidth(96)
        self.run_btn.clicked.connect(self.execute)
        actions.addWidget(self.run_btn)
        self.sample_btn = QPushButton("填入示例")
        self.sample_btn.setToolTip("把当前工具的示例填进输入框，再点「执行」")
        self.sample_btn.clicked.connect(self.fill_sample)
        actions.addWidget(self.sample_btn)
        self.copy_btn = QPushButton("复制结果")
        self.copy_btn.clicked.connect(self.copy_result)
        actions.addWidget(self.copy_btn)
        self.swap_btn = QPushButton("用结果再算一次")
        self.swap_btn.setToolTip("把结果放回输入框，方便接着解码 / 反向转换")
        self.swap_btn.clicked.connect(self.swap)
        actions.addWidget(self.swap_btn)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(self.clear)
        actions.addWidget(self.clear_btn)
        actions.addStretch(1)
        self.status = QLabel("")
        self.status.setObjectName("ToolStatus")
        self.status.setMinimumWidth(110)
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        actions.addWidget(self.status)
        right_layout.addLayout(actions)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([270, 670])
        root.addWidget(splitter, 1)

        self._hint(TOOLS[0])
        self.tool_list.blockSignals(True)
        self.tool_list.setCurrentItem(self.tool_items[TOOLS[0]])
        self.tool_list.blockSignals(False)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.execute)
        QShortcut(QKeySequence("Ctrl+Enter"), self, activated=self.execute)
        translate_qt_tree(self)
        # 翻译之后再刷新一遍按当前工具生成的文字（工具名本身不翻译）
        self._apply_tool(TOOLS[0], clear_io=True)

    # ---------------- 构件 ----------------
    def _make_io_column(self, title: str, attr: str) -> QFrame:
        p = self.palette
        box = QFrame()
        box.setObjectName("ToolIoBox")
        box.setStyleSheet(
            f"QFrame#ToolIoBox {{ background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 10px; }}"
        )
        layout = QVBoxLayout(box)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(6)
        label = QLabel(title)
        label.setObjectName("ToolIoLabel")
        layout.addWidget(label)
        editor = QPlainTextEdit()
        editor.setObjectName("ToolSource" if attr == "source" else "ToolOutput")
        editor.setFrameShape(QFrame.NoFrame)
        editor.setStyleSheet(
            f"QPlainTextEdit {{ background: {p['panel2']}; border: 1px solid {p['border']}; border-radius: 6px;"
            f" padding: 8px; color: {p['text']}; selection-background-color: {p['selection']};"
            f" font-family: Cascadia Mono, Consolas, monospace; font-size: 10pt; }}"
        )
        if attr == "output":
            editor.setReadOnly(True)
        layout.addWidget(editor, 1)
        setattr(self, attr, editor)
        return box

    def _make_arrow(self) -> QLabel:
        arrow = QLabel("→")
        arrow.setObjectName("ToolArrow")
        arrow.setAlignment(Qt.AlignCenter)
        arrow.setFixedWidth(22)
        return arrow

    # ---------------- 工具选择 / 显示 ----------------
    def _tool_row_changed(self, current: QListWidgetItem | None, previous: QListWidgetItem | None = None) -> None:
        if current is None:
            return
        tool = current.data(Qt.UserRole)
        if tool:
            self._apply_tool(str(tool), clear_io=True)

    def _hint(self, name: str) -> None:
        self.help_label.setText(t(TOOL_HELP.get(name, "")))
        self.source.setPlaceholderText(t(TOOL_PLACEHOLDERS.get(name, "输入内容")))

    def _apply_tool(self, name: str, *, clear_io: bool) -> None:
        self._current_tool = name
        self._current_group = group_of(name)
        self.group_label.setText(t(self._current_group or "小工具"))
        self.tool_title.setText(name)
        self._hint(name)
        if clear_io:
            self.source.clear()
            self.output.clear()
            self.status.setText("输入后点执行" if name in TOOL_SAMPLES else "直接点执行")
        self.sample_btn.setVisible(name in TOOL_SAMPLES)

    def select_tool(self, name: str) -> bool:
        item = self.tool_items.get(name)
        if item is None:
            return False
        self.tool_list.blockSignals(True)
        self.tool_list.setCurrentItem(item)
        self.tool_list.scrollToItem(item, QAbstractItemView.PositionAtCenter)
        self.tool_list.blockSignals(False)
        self._apply_tool(name, clear_io=True)
        return True

    def select_category(self, name: str) -> bool:
        """兼容旧调用：传入分组名时选中该组第一个工具。"""
        for group, items in TOOL_GROUPS:
            if group == name and items:
                return self.select_tool(items[0])
        if name in self.tool_items:
            return self.select_tool(name)
        return False

    def visible_tools(self) -> list[str]:
        return list(TOOLS)

    def current_tool(self) -> str:
        return self._current_tool

    # ---------------- 操作 ----------------
    def fill_sample(self) -> None:
        sample = TOOL_SAMPLES.get(self._current_tool)
        if not sample:
            return
        self.source.setPlainText(sample)
        self.output.clear()
        self.status.setText("已填入示例")

    def execute(self) -> None:
        name = self._current_tool
        text = self.source.toPlainText()
        try:
            if not text.strip() and name in TOOL_SAMPLES:
                text = TOOL_SAMPLES[name]
                self.source.setPlainText(text)
            result = run_tool(name, text)
        except Exception as exc:
            self.output.setPlainText(f"失败：{exc}")
            self.status.setText("执行失败")
            return
        self.output.setPlainText(result)
        self.status.setText(f"完成 · {len(result):,} 字")

    def copy_result(self) -> None:
        text = self.output.toPlainText()
        if not text:
            self.status.setText("还没有结果")
            return
        QGuiApplication.clipboard().setText(text)
        self.status.setText("已复制结果")

    def swap(self) -> None:
        text = self.output.toPlainText()
        if not text:
            self.status.setText("还没有结果")
            return
        self.source.setPlainText(text)
        self.output.clear()
        self.status.setText("已把结果放回输入框")

    def clear(self) -> None:
        self.source.clear()
        self.output.clear()
        self.status.setText("已清空")

    # ---------------- 功能入口 ----------------
    def _open_feature(self, key: str) -> None:
        self.accept()
        self.feature_requested.emit(key)

    def open_editor(self) -> None:
        """兼容旧调用：聊天记录编辑器现在也是工具箱里的一个功能。"""
        self._open_feature("editor")
