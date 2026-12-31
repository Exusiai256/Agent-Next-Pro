"""Pro 版对话页：一个 session 一个 tab"""

from __future__ import annotations

import base64
import html
import json
import mimetypes
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import markdown
from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import api, harness
from ..i18n import t, translate_qt_tree
from ..office_text import extract_office_text, is_office
from ..prompt_import import extract_prompt
from ..ui.theme import palette


def confirm_full_access(parent) -> bool:
    """选择「全部访问权限」前的二次确认；默认按钮是取消。"""
    answer = QMessageBox.question(
        parent,
        "全部访问权限 · 二次确认",
        "确定要开启「全部访问权限」吗？\n\n"
        "开启后，模型可以读写这台电脑上的任意位置、运行任意命令"
        "（受保护的系统目录和需要管理员的命令仍会被拦住，并提示用管理员身份打开 bat）。\n\n"
        "如果只是普通任务，建议留在「可读全盘 · 只写工作区」。",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    return answer == QMessageBox.Yes


def confirm_auto_approve(parent) -> bool:
    """勾「自动允许所有工具调用」前的二次确认；默认按钮是取消。"""
    answer = QMessageBox.question(
        parent,
        "自动允许所有工具调用 · 二次确认",
        "确定要让模型调用工具时不再逐次弹框确认吗？\n\n"
        "开启后，模型会在没有你确认的情况下直接写文件、删文件、运行 PowerShell 命令；"
        "如果它理解错了你的意思，可能来不及拦下。\n\n"
        "更稳妥的做法：保持关闭，每次调用都先看一眼工具名和参数。",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    return answer == QMessageBox.Yes


def _time(ts: str) -> str:
    try:
        return datetime.fromisoformat(str(ts)).strftime("%H:%M")
    except Exception:
        return ""


def append_html_block(browser: QTextBrowser, fragment: str) -> None:
    cursor = browser.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    cursor.insertBlock()
    cursor.insertHtml(fragment)
    browser.setTextCursor(cursor)


def _format_tool_args(name: str, args: dict[str, Any]) -> str:
    """把工具参数整理成人能一眼看明白的样子，给审批框用。"""
    if name == "run_shell":
        parts = [f"命令：\n{args.get('command') or ''}"]
        if args.get("cwd"):
            parts.append(f"工作目录：{args['cwd']}")
        if args.get("timeout"):
            parts.append(f"超时：{args['timeout']} 秒")
        return "\n".join(parts)
    if name == "write_file":
        content = str(args.get("content") or "")
        preview = content
        if len(content) > 4000:
            preview = content[:4000] + f"\n…（共 {len(content)} 字，只预览前 4000 字）"
        mode = "追加" if str(args.get("mode") or "overwrite").lower() == "append" else "覆盖"
        return f"路径：{args.get('path') or ''}\n方式：{mode}\n内容：\n{preview}"
    if name == "read_file":
        parts = [f"路径：{args.get('path') or ''}"]
        if args.get("offset"):
            parts.append(f"起始行：{args['offset']}")
        if args.get("limit"):
            parts.append(f"读取行数：{args['limit']}")
        return "\n".join(parts)
    if name == "list_dir":
        return f"目录：{args.get('path') or '（工作目录）'}"
    return json.dumps(args, ensure_ascii=False, indent=2)


class ToolApprovalDialog(QDialog):
    """HARNESS 里模型要动手之前先问一声。"""

    def __init__(self, parent, name: str, args: dict[str, Any]):
        super().__init__(parent)
        self.setWindowTitle("HARNESS · 允许执行工具？")
        self.resize(660, 440)
        layout = QVBoxLayout(self)
        title = QLabel(f"模型想调用工具：{name}")
        title.setObjectName("Title")
        layout.addWidget(title)
        hint = QLabel(
            "点「允许」才会真的在这台电脑上执行；点「拒绝」模型只会收到一句「用户拒绝了」，不会动手。"
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlainText(_format_tool_args(name, args))
        layout.addWidget(self.detail, 1)
        buttons = QDialogButtonBox()
        allow = buttons.addButton("允许", QDialogButtonBox.AcceptRole)
        allow.setObjectName("Primary")
        buttons.addButton("拒绝", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        translate_qt_tree(self)


class ChatTab(QWidget):
    changed = Signal(int)
    log_signal = Signal(str, str)
    stream_signal = Signal(object)
    approval_signal = Signal(object)

    def __init__(self, app, session_id: int):
        super().__init__()
        self.app = app
        self.session_id = session_id
        self.stream_signal.connect(self._on_stream)
        self.approval_signal.connect(self._show_approval)
        self.stop_event: threading.Event | None = None
        self.busy = False
        self._stream_text = ""
        self._stream_reasoning = ""
        self._stream_error = ""
        self._usage: dict[str, Any] = {}
        self._retry_armed = False
        self._request_harness = False
        # 新分支/重新生成/编辑重发时，下一条新消息挂在哪个父节点下
        self._reply_parent_id: int | None = None
        self._edit_parent_id: int = 0
        self._branch_buttons: list[QPushButton] = []
        self._admin_notified = False
        self._approval_lock = threading.Lock()
        self._approval_event: threading.Event | None = None
        self._approval_result = False
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.timeout.connect(self._render)
        self.attachments: list[dict[str, Any]] = []
        self._edit_position: int | None = None
        self._build()
        self.reload()
        self._sync_harness_from_settings()
        translate_qt_tree(self)


    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.transcript = QTextBrowser()
        self.transcript.setObjectName("Transcript")
        self.transcript.setOpenExternalLinks(False)
        self.transcript.anchorClicked.connect(self._on_anchor_clicked)
        root.addWidget(self.transcript, 1)

        self.stream_view = QTextBrowser()
        self.stream_view.setObjectName("Transcript")
        self.stream_view.setOpenExternalLinks(True)
        self.stream_view.setMaximumHeight(240)
        self.stream_view.hide()
        root.addWidget(self.stream_view)

        # 分支切换条：当前对话有分支时出现在消息下方
        self.branch_bar = QFrame()
        self.branch_bar.setObjectName("BranchBar")
        self.branch_layout = QHBoxLayout(self.branch_bar)
        self.branch_layout.setContentsMargins(16, 4, 16, 2)
        self.branch_layout.setSpacing(6)
        self.branch_info_label = QLabel("")
        self.branch_info_label.setObjectName("Muted")
        self.branch_layout.addWidget(self.branch_info_label)
        self.branch_layout.addStretch(1)
        self.branch_bar.hide()
        root.addWidget(self.branch_bar)

        actions = QFrame()
        actions_layout = QHBoxLayout(actions)
        actions_layout.setContentsMargins(16, 6, 16, 0)
        actions_layout.setSpacing(5)
        for label, slot in (
            ("对话提示词", self.edit_session_prompt),
            ("重新生成", self.regenerate_last),
            ("重试", self.retry_last),
            ("复制回复", self.copy_last),
            ("编辑上一条", self.edit_last_user),
            ("删除最后一轮", self.delete_last_turn),
            ("＋ 新分支", self.new_branch),
        ):
            button = QPushButton(label)
            button.setFlat(True)
            button.clicked.connect(slot)
            actions_layout.addWidget(button)
            if label == "重试":
                self.retry_btn = button
                button.setEnabled(False)
        actions_layout.addStretch(1)
        self.status_label = QLabel("")
        self.status_label.setObjectName("Muted")
        actions_layout.addWidget(self.status_label)
        root.addWidget(actions)

        composer_wrap = QFrame()
        composer_layout = QVBoxLayout(composer_wrap)
        composer_layout.setContentsMargins(16, 4, 16, 12)
        composer_layout.setSpacing(6)
        self.attachment_label = QLabel("")
        self.attachment_label.setObjectName("Muted")
        self.attachment_label.hide()
        composer_layout.addWidget(self.attachment_label)

        self.editor = QPlainTextEdit()
        self.editor.setObjectName("Composer")
        self.editor.setPlaceholderText("输入消息，Enter 发送，Shift+Enter 换行")
        self.editor.setFixedHeight(78)
        self.editor.installEventFilter(self)
        composer_layout.addWidget(self.editor)

        bottom = QHBoxLayout()
        self.attach_btn = QPushButton("附件")
        self.attach_btn.clicked.connect(self.pick_attachments)
        bottom.addWidget(self.attach_btn)
        self.harness_check = QCheckBox("HARNESS")
        self.harness_check.setToolTip(
            "让模型调用工具：运行 PowerShell、读文件、写文件、列目录。每次动手前都会先问你。"
        )
        self.harness_check.setChecked(
            bool(self.app.db.get_setting("harness_enabled", 0))
        )
        self.harness_check.toggled.connect(self._toggle_harness)
        bottom.addWidget(self.harness_check)
        self.access_combo = QComboBox()
        for mode in harness.ACCESS_MODES:
            self.access_combo.addItem(harness.access_mode_label(mode), mode)
        self.access_combo.currentIndexChanged.connect(self._on_access_changed)
        bottom.addWidget(self.access_combo)
        self.workspace_label = QLabel("工作区")
        self.workspace_label.setObjectName("Faint")
        bottom.addWidget(self.workspace_label)
        self.clear_edit_btn = QPushButton("取消编辑")
        self.clear_edit_btn.clicked.connect(self.cancel_edit)
        self.clear_edit_btn.hide()
        bottom.addWidget(self.clear_edit_btn)
        bottom.addStretch(1)
        self.profile_label = QLabel("")
        self.profile_label.setObjectName("Faint")
        bottom.addWidget(self.profile_label)
        self.send_btn = QPushButton("发送")
        self.send_btn.setObjectName("Primary")
        self.send_btn.clicked.connect(self.send_or_stop)
        bottom.addWidget(self.send_btn)
        composer_layout.addLayout(bottom)
        root.addWidget(composer_wrap)

    def _toggle_harness(self, checked: bool) -> None:
        self.app.db.set_setting("harness_enabled", 1 if checked else 0)
        self._refresh_harness_controls()
        if checked:
            state = "管理员权限" if harness.is_admin() else "普通权限（涉及管理员操作时会提示）"
            mode = harness.normalize_access_mode(self.app.db.get_setting("harness_access_mode", harness.ACCESS_WORKSPACE))
            self.status_label.setText(f"HARNESS 已开启 · {harness.access_mode_label(mode)} · {state}")
        else:
            self.status_label.setText("HARNESS 已关闭")

    def _workspace_path(self) -> str:
        return str(
            self.app.db.get_setting("harness_workspace", "") or harness.default_workspace()
        )

    def _sync_harness_from_settings(self) -> None:
        """从设置里读回 HARNESS 开关、工作区和权限，只更新界面不落库。"""
        enabled = bool(self.app.db.get_setting("harness_enabled", 0))
        mode = harness.normalize_access_mode(
            self.app.db.get_setting("harness_access_mode", harness.ACCESS_WORKSPACE)
        )
        self.harness_check.blockSignals(True)
        self.harness_check.setChecked(enabled)
        self.harness_check.blockSignals(False)
        self.access_combo.blockSignals(True)
        index = self.access_combo.findData(mode)
        self.access_combo.setCurrentIndex(index if index >= 0 else 0)
        self.access_combo.blockSignals(False)
        self._refresh_harness_controls()
        if enabled:
            state = "管理员权限" if harness.is_admin() else "普通权限（涉及管理员操作时会提示）"
            self.status_label.setText(
                f"HARNESS 已开启 · {harness.access_mode_label(mode)} · {state}"
            )

    def refresh_harness(self) -> None:
        self._sync_harness_from_settings()

    def refresh_i18n(self) -> None:
        # 下拉框的选项是按 data 存的，翻译后按 data 找回当前项
        labels = getattr(self.access_combo, "_i18n_items", None)
        if labels is not None:
            for index, source in enumerate(labels[: self.access_combo.count()]):
                self.access_combo.setItemText(index, t(source))
        if hasattr(self, "workspace_label"):
            self.workspace_label.setText(t("工作区"))
        self._refresh_harness_controls()

    def _refresh_harness_controls(self) -> None:
        enabled = bool(self.harness_check.isChecked())
        workspace = self._workspace_path()
        mode = harness.normalize_access_mode(self.access_combo.currentData())
        self.access_combo.setEnabled(enabled)
        self.workspace_label.setEnabled(enabled)
        self.access_combo.setToolTip(
            harness.ACCESS_HINTS[mode] + f"\n工作区文件夹：{workspace}"
        )
        self.workspace_label.setToolTip(
            f"HARNESS 工作区：{workspace}\n工作区是程序目录下的 workspace 文件夹，可在 设置 → HARNESS 里更改。"
        )
        self.harness_check.setToolTip(
            "让模型调用工具：运行 PowerShell、读文件、写文件、列目录。每次动手前都会先问你。\n"
            f"勾上后可以选工作区权限；工作区文件夹：{workspace}"
        )

    def _on_access_changed(self, _index: int) -> None:
        new_mode = harness.normalize_access_mode(self.access_combo.currentData())
        previous = harness.normalize_access_mode(
            self.app.db.get_setting("harness_access_mode", harness.ACCESS_WORKSPACE)
        )
        if new_mode == harness.ACCESS_FULL and previous != harness.ACCESS_FULL:
            if not confirm_full_access(self):
                self.access_combo.blockSignals(True)
                back = self.access_combo.findData(previous)
                self.access_combo.setCurrentIndex(back if back >= 0 else 0)
                self.access_combo.blockSignals(False)
                self._refresh_harness_controls()
                self.status_label.setText("已取消：仍保持「" + harness.access_mode_label(previous) + "」")
                return
        self.app.db.set_setting("harness_access_mode", new_mode)
        self._refresh_harness_controls()
        if self.harness_check.isChecked():
            self.status_label.setText(
                "HARNESS 已开启 · " + harness.access_mode_label(new_mode)
            )

    def eventFilter(self, obj, event):
        if obj is self.editor and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                if event.modifiers() & Qt.ShiftModifier:
                    return super().eventFilter(obj, event)
                self.send_or_stop()
                return True
            if event.key() == Qt.Key_V and event.modifiers() & Qt.ControlModifier:
                if self._clipboard_attach():
                    return True
        return super().eventFilter(obj, event)

    def _clipboard_attach(self) -> bool:
        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData()
        if mime is not None and mime.hasUrls():
            paths = [
                Path(url.toLocalFile())
                for url in mime.urls()
                if url.isLocalFile()
            ]
            paths = [path for path in paths if path.is_file()]
            if paths:
                for path in paths:
                    try:
                        self._add_attachment(path)
                    except OSError as exc:
                        QMessageBox.warning(self, "附件读取失败", str(exc))
                self._refresh_attachments()
                return True
        if mime is not None and mime.hasImage():
            image = clipboard.image()
            if not image.isNull():
                folder = Path(self.app.data_dir) / "attachments"
                folder.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                path = folder / f"clipboard-{stamp}.png"
                if image.save(str(path), "PNG"):
                    self._add_attachment(path)
                    self._refresh_attachments()
                    return True
        return False


    def session(self) -> dict[str, Any]:
        return self.app.db.get_session(self.session_id) or {}

    def profile(self) -> dict[str, Any]:
        profile = self.app.db.get_profile(self.app.active_profile_id)
        if profile is not None:
            return profile
        session = self.session()
        profile = self.app.db.get_profile(session.get("profile_id"))
        return profile or {}

    def reload(self) -> None:
        self._messages = self.app.db.messages(self.session_id)
        self.profile_label.setText(self.profile().get("model", ""))
        self._render()

    def refresh_profile_label(self) -> None:
        self.profile_label.setText(self.profile().get("model", ""))

    def session_prompt(self) -> str:
        return str(self.session().get("system_prompt") or "").strip()

    def edit_session_prompt(self) -> None:
        dialog = SessionPromptDialog(self)
        if dialog.exec() == QDialog.Accepted:
            self.app.db.set_session_prompt(self.session_id, dialog.prompt())
            if self.app.db.get_session(self.session_id) is not None:
                self.app.refresh_sessions()
            self.status_label.setText("对话提示词已保存")

    def _message_html(self, message: dict) -> str:
        theme = self.app.theme_name
        p = palette(theme, getattr(self.app, "theme_custom", None))
        role = message.get("role")
        if role == "tool":
            name = str(message.get("tool_name") or "工具")
            content = str(message.get("content") or "")
            admin_hit = harness.looks_like_admin_error(content) or harness.ADMIN_MESSAGE in content
            tool_meta = " · ".join(
                part for part in (_time(message.get("created_at", "")),) if part
            )
            border = p["danger"] if admin_hit else p["border"]
            return (
                f"<div style='margin:2px 0 10px 14px; padding:6px 10px; "
                f"background:{p['panel2']}; border-left:2px solid {border};'>"
                f"<div style='color:{p['muted']}; font-weight:600; font-size:0.92em;'>"
                f"工具结果 · {html.escape(name)}"
                f" <span style='color:{p['faint']}; font-weight:400;'>{tool_meta}</span></div>"
                f"<pre style='margin:4px 0 0 0; white-space:pre-wrap; color:{p['code_text']}; "
                f"font-family:Consolas,Microsoft YaHei UI; font-size:0.92em;'>"
                + html.escape(content)
                + "</pre></div>"
            )
        is_user = role == "user"
        color = p["user"] if is_user else p["ai"]
        label = "你" if is_user else "Agent Next"
        meta = " · ".join(
            part
            for part in (
                _time(message.get("created_at", "")),
                message.get("model") if not is_user else "",
            )
            if part
        )
        reasoning = str(message.get("reasoning") or "").strip()
        content = str(message.get("content") or "")
        calls = message.get("tool_calls") or []
        calls_html = ""
        if calls:
            rows = []
            for call in calls:
                if not isinstance(call, dict):
                    continue
                cname = str(call.get("name") or "")
                raw = str(call.get("arguments") or "{}")
                try:
                    pretty = json.dumps(json.loads(raw), ensure_ascii=False)
                except Exception:
                    pretty = raw
                if len(pretty) > 1200:
                    pretty = pretty[:1200] + "…"
                rows.append(
                    f"<div style='margin:2px 0;'><span style='color:{p['accent']}; font-weight:600;'>"
                    f"调用工具 · {html.escape(cname)}</span>"
                    f"<pre style='margin:2px 0 0 0; white-space:pre-wrap; color:{p['code_text']}; "
                    f"font-family:Consolas,Microsoft YaHei UI; font-size:0.9em;'>"
                    + html.escape(pretty)
                    + "</pre></div>"
                )
            if rows:
                calls_html = (
                    f"<div style='margin:5px 0 2px 0; padding:6px 8px; background:{p['code_bg']};'>"
                    + "".join(rows)
                    + "</div>"
                )
        rendered = markdown.markdown(
            content,
            extensions=["fenced_code", "tables", "nl2br", "sane_lists"],
        )
        attachments = message.get("attachments") or []
        attachment_html = ""
        if attachments:
            names = [
                html.escape(str(attachment.get("name") or "附件"))
                for attachment in attachments
            ]
            attachment_html = (
                f"<div style='color:{p['muted']}; font-size:0.9em; margin-top:4px;'>"
                + "附件：" + "、".join(names)
                + "</div>"
            )
        reasoning_html = ""
        if reasoning:
            reasoning_html = (
                f"<div style='border-left:3px solid {p['border']}; padding:4px 8px; "
                f"margin:4px 0; color:{p['quote']}; font-size:0.92em;'>"
                + html.escape(reasoning).replace("\n", "<br>")
                + "</div>"
            )
        return (
            f"<div style='margin:8px 0 18px 0; padding:10px 12px; "
            f"background:{p['panel']}; border-left:3px solid {color};'>"
            f"<div style='color:{color}; font-weight:600;'>{label}"
            f" <span style='color:{p['faint']}; font-weight:400;'>{meta}</span></div>"
            f"{reasoning_html}{calls_html}<div style='margin-top:5px;'>{rendered}</div>"
            f"{attachment_html}{self._branch_badge_html(message, p)}</div>"
        )

    @staticmethod
    def _branch_badge_html(message: dict, p: dict) -> str:
        """消息下方的小分支标识：只在有多个兄弟分支时显示「N 个分支」与编号。"""
        count = int(message.get("branch_count") or 0)
        if count <= 1:
            return ""
        labels = message.get("branch_labels") or []
        chips = []
        for item in labels:
            label = html.escape(str(item.get("label") or ""))
            if item.get("active"):
                chips.append(
                    f"<span style='color:{p['on_accent']}; background:{p['accent']}; "
                    f"padding:1px 7px; border-radius:3px; font-weight:600;'>{label}</span>"
                )
            else:
                chips.append(
                    f"<a href='branch:{int(item.get('id') or 0)}' style='color:{p['muted']}; "
                    f"text-decoration:none; padding:1px 7px; border:1px solid {p['border']}; "
                    f"border-radius:3px;'>{label}</a>"
                )
        return (
            f"<div style='margin-top:8px; padding-top:6px; border-top:1px dashed {p['border']}; "
            f"font-size:0.9em;'>"
            f"<span style='color:{p['muted']};'>{count} 个分支</span>"
            f"<span style='color:{p['faint']};'> · </span>"
            + " ".join(chips)
            + f"<span style='color:{p['faint']}; margin-left:6px;'>当前：{html.escape(str(message.get('branch_label') or '1'))}</span>"
            + "</div>"
        )

    def _html(self) -> str:
        p = palette(self.app.theme_name, getattr(self.app, "theme_custom", None))
        pieces = [
            f"<body style='font-family:Microsoft YaHei UI; color:{p['text']};'>"
        ]
        for message in self._messages:
            if message.get("role") == "system":
                continue
            pieces.append(self._message_html(message))
        pieces.append("</body>")
        return "".join(pieces)

    # ---- 会话内分支 ----
    def _on_anchor_clicked(self, url) -> None:
        text = url.toString() if hasattr(url, "toString") else str(url)
        if text.startswith("branch:"):
            try:
                message_id = int(text.split(":", 1)[1])
            except (TypeError, ValueError):
                return
            self.switch_branch(message_id)
        elif text.startswith("http://") or text.startswith("https://"):
            QDesktopServices.openUrl(url)

    def switch_branch(self, message_id: int) -> None:
        """点击分支编号：切到该兄弟分支（同一个会话，不新开标签）。"""
        if self.busy:
            self.status_label.setText("正在生成，稍后再切换分支")
            return
        if not self.app.db.switch_branch(self.session_id, int(message_id)):
            return
        self._messages = self.app.db.messages(self.session_id)
        self._render()
        self.status_label.setText("已切换分支")

    def _refresh_branch_bar(self) -> None:
        """刷新分支条：当前激活路径上有分支时，显示 N 个分支 + 可点击编号。"""
        for button in list(self._branch_buttons):
            self.branch_layout.removeWidget(button)
            button.deleteLater()
        self._branch_buttons = []
        active = None
        for message in self._messages:
            if int(message.get("branch_count") or 0) > 1:
                active = message
        if active is None:
            self.branch_bar.hide()
            return
        labels = active.get("branch_labels") or []
        self.branch_info_label.setText(
            f"{len(labels)} 个分支 · 当前 {active.get('branch_label') or '1'}"
        )
        for item in labels:
            button = QPushButton(str(item.get("label") or ""))
            button.setFlat(True)
            button.setObjectName("BranchChipActive" if item.get("active") else "BranchChip")
            button.setCursor(Qt.PointingHandCursor)
            button.setToolTip("切换到这个分支" if not item.get("active") else "当前分支")
            button.clicked.connect(lambda _=False, mid=int(item.get("id") or 0): self.switch_branch(mid))
            self.branch_layout.addWidget(button)
            self._branch_buttons.append(button)
        self.branch_bar.show()

    def _append_message_html(self, message: dict) -> None:
        append_html_block(self.transcript, self._message_html(message))
        QTimer.singleShot(0, self._scroll_bottom)
        QTimer.singleShot(60, self._scroll_bottom)

    def _render(self) -> None:
        scroll = self.transcript.verticalScrollBar()
        old_value = scroll.value()
        at_bottom = scroll.value() >= scroll.maximum() - 20
        self.transcript.setHtml(self._html())
        if at_bottom:
            QTimer.singleShot(0, self._scroll_bottom)
            QTimer.singleShot(80, self._scroll_bottom)
        else:
            QTimer.singleShot(0, lambda value=old_value: scroll.setValue(value))
        self.profile_label.setText(self.profile().get("model", ""))
        self._refresh_branch_bar()

    def _scroll_bottom(self) -> None:
        scroll = self.transcript.verticalScrollBar()
        scroll.setValue(scroll.maximum())

    def refresh_theme(self) -> None:
        self._render()
        self._sync_harness_from_settings()


    def pick_attachments(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择附件",
            str(Path.home()),
            "图片 / Office / 文本 (*.png *.jpg *.jpeg *.webp *.gif *.docx *.xlsx *.pptx *.txt *.md *.log *.json *.csv *.py);;所有文件 (*.*)",
        )
        for raw in paths:
            path = Path(raw)
            try:
                self._add_attachment(path)
            except OSError as exc:
                QMessageBox.warning(self, "附件读取失败", str(exc))
        self._refresh_attachments()

    def _add_attachment(self, path: Path) -> None:
        suffix = path.suffix.lower()
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}:
            data = base64.b64encode(path.read_bytes()).decode("ascii")
            self.attachments.append(
                {
                    "kind": "image",
                    "name": path.name,
                    "path": str(path),
                    "data_url": f"data:{mime};base64,{data}",
                }
            )
            return
        if is_office(path):
            text = extract_office_text(path)
            if not text.strip():
                QMessageBox.warning(self, "无法读取内容", f"未从 {path.name} 中读取到文字内容")
                return
            self.attachments.append(
                {
                    "kind": "text",
                    "name": path.name,
                    "path": str(path),
                    "text": text[:120000],
                    "source": "office",
                }
            )
            return
        if mime.startswith("text/") or suffix in {
            ".txt", ".md", ".markdown", ".log", ".json", ".csv", ".py",
            ".ini", ".cfg", ".yaml", ".yml", ".xml", ".html", ".css", ".js",
        }:
            raw = path.read_bytes()
            for encoding in ("utf-8-sig", "utf-8", "gb18030"):
                try:
                    text = raw.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                text = raw.decode("utf-8", "replace")
            self.attachments.append(
                {
                    "kind": "text",
                    "name": path.name,
                    "path": str(path),
                    "text": text[:120000],
                }
            )
            return
        size = path.stat().st_size
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        self.attachments.append(
            {
                "kind": "binary",
                "name": path.name,
                "path": str(path),
                "mime": mime,
                "size": size,
                "data_url": f"data:{mime};base64,{data}",
            }
        )

    def _refresh_attachments(self) -> None:
        if self.attachments:
            names = "、".join(str(item.get("name")) for item in self.attachments)
            self.attachment_label.setText("待发送附件：" + names)
            self.attachment_label.show()
        else:
            self.attachment_label.hide()

    def clear_attachments(self) -> None:
        self.attachments.clear()
        self._refresh_attachments()


    def send_or_stop(self) -> None:
        if self.busy:
            self.stop()
        else:
            self.send()

    def send(self) -> None:
        text = self.editor.toPlainText().strip()
        if not text and not self.attachments:
            return
        profile = self.profile()
        if not profile.get("base_url"):
            QMessageBox.warning(self, "没有配置", "先在设置里填接口地址")
            return
        if str(profile.get("api_key") or "").strip() == "" and "127.0.0.1" not in profile.get("base_url", "") and "localhost" not in profile.get("base_url", ""):
            QMessageBox.warning(self, "没有 API Key", "先在设置里填 API Key")
            return
        # 编辑重发 = 在原消息的父节点下新建一条兄弟分支，旧消息保留可随时切回；
        # 「＋ 新分支」带文字发送 = 在上一条用户消息的父节点下新建兄弟用户分支。
        parent_id: int | None = None
        if self._edit_position is not None:
            parent_id = int(self._edit_parent_id or 0)
            self._edit_position = None
            self._edit_parent_id = 0
            self.clear_edit_btn.hide()
            edited = True
        else:
            edited = False
            if self._reply_parent_id is not None:
                parent_id = int(self._reply_parent_id or 0)
            self._reply_parent_id = None
        was_empty = not self._messages
        self.app.db.add_message(
            self.session_id,
            "user",
            text,
            attachments=list(self.attachments),
            parent_id=parent_id,
        )
        self.app.db.set_session_profile(self.session_id, profile.get("id"))
        self.attachments.clear()
        self._refresh_attachments()
        self.editor.clear()
        self._messages = self.app.db.messages(self.session_id)
        self._stream_text = ""
        self._stream_reasoning = ""
        self._stream_error = ""
        if edited or was_empty:
            self._render()
        elif self._messages:
            self._append_message_html(self._messages[-1])
        self._request()

    def _request(self) -> None:
        profile = self.profile()
        messages = self.app.db.messages(self.session_id)
        session_prompt = self.session_prompt() or None
        effective_prompt = session_prompt
        limit = int(self.app.db.get_setting("context_limit_tokens", 160000))
        messages, trimmed = api.limit_context(messages, limit)
        if trimmed:
            self.status_label.setText("上下文已按上限裁剪…")
            self.log_signal.emit(
                "CONTEXT",
                f"上下文裁剪：保留 {len(messages)} 条 / 上限约 {limit:,} tokens",
            )
        self.busy = True
        self.stop_event = threading.Event()
        self.send_btn.setText("停止")
        self.send_btn.setObjectName("Danger")
        self.send_btn.style().unpolish(self.send_btn)
        self.send_btn.style().polish(self.send_btn)
        self.status_label.setText("正在生成…")
        self._stream_text = ""
        self._stream_reasoning = ""
        self._stream_error = ""
        self._usage = {}
        self._retry_armed = False
        self._admin_notified = False
        self._request_harness = bool(self.harness_check.isChecked())
        self.stream_view.clear()
        self.stream_view.show()
        self._stream_last_kind = ""
        retry_options = {
            "enabled": bool(self.app.db.get_setting("auto_retry", 1)),
            "count": int(self.app.db.get_setting("retry_count", 2) or 0),
            "delay": float(self.app.db.get_setting("retry_delay", 2) or 0),
        }

        def log(tag: str, text: str) -> None:
            self.log_signal.emit(tag, text)

        def run() -> None:
            try:
                if self._request_harness:
                    workspace = str(
                        self.app.db.get_setting("harness_workspace", "")
                        or harness.default_workspace()
                    )
                    max_rounds = int(self.app.db.get_setting("harness_max_rounds", 12) or 12)
                    auto_approve = bool(self.app.db.get_setting("harness_auto_approve", 0))
                    access_mode = harness.normalize_access_mode(
                        self.app.db.get_setting("harness_access_mode", harness.ACCESS_WORKSPACE)
                    )
                    events = harness.run_agent(
                        profile,
                        messages,
                        stop_event=self.stop_event,
                        logger=log,
                        prompt=effective_prompt,
                        retry=retry_options,
                        workspace=workspace,
                        max_rounds=max_rounds,
                        approver=None if auto_approve else self._approve_tool,
                        access_mode=access_mode,
                    )
                else:
                    events = api.stream_chat(
                        profile,
                        messages,
                        self.stop_event,
                        log,
                        prompt=effective_prompt,
                        retry=retry_options,
                    )
                for event in events:
                    self.stream_signal.emit(event)
            except api.ApiError as exc:
                self.stream_signal.emit({"type": "error", "message": str(exc)})
            except Exception as exc:
                self.stream_signal.emit({"type": "error", "message": f"未知错误：{exc}"})

        threading.Thread(target=run, daemon=True).start()

    def _stream_cursor(self):
        cursor = self.stream_view.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        return cursor

    def _stream_insert(self, cursor) -> None:
        self.stream_view.setTextCursor(cursor)
        self.stream_view.verticalScrollBar().setValue(
            self.stream_view.verticalScrollBar().maximum()
        )

    def _append_stream(self, text: str) -> None:
        # 兼容旧调用：正文按纯文本追加
        self._append_stream_content(text)

    def _append_stream_content(self, text: str) -> None:
        cursor = self._stream_cursor()
        if getattr(self, "_stream_last_kind", "") == "reasoning":
            cursor.insertBlock()
        cursor.insertText(text)
        self._stream_last_kind = "content"
        self._stream_insert(cursor)

    def _append_stream_reasoning(self, text: str) -> None:
        p = palette(self.app.theme_name, getattr(self.app, "theme_custom", None))
        cursor = self._stream_cursor()
        if getattr(self, "_stream_last_kind", "") == "content":
            cursor.insertBlock()
        if not self._stream_reasoning:
            cursor.insertBlock()
        cursor.insertHtml(
            f"<span style=\"color:{p['quote']}; font-size:0.92em;\">"
            + html.escape(text).replace("\n", "<br>")
            + "</span>"
        )
        self._stream_last_kind = "reasoning"
        self._stream_insert(cursor)

    # ---- HARNESS 工具审批：工作线程里等，主线程弹框 ----
    def _approve_tool(self, name: str, args: dict[str, Any]) -> bool:
        event = threading.Event()
        with self._approval_lock:
            self._approval_event = event
            self._approval_result = False
        self.approval_signal.emit({"name": name, "args": args})
        while not event.wait(0.1):
            if self.stop_event is not None and self.stop_event.is_set():
                return False
            if getattr(self.app, "_closing", False):
                return False
        return bool(self._approval_result)

    def _show_approval(self, payload: dict) -> None:
        name = str(payload.get("name") or "")
        args = payload.get("args") or {}
        approved = False
        if not getattr(self.app, "_closing", False) and self.stop_event is not None:
            dialog = ToolApprovalDialog(self, name, args)
            approved = dialog.exec() == QDialog.Accepted
        with self._approval_lock:
            self._approval_result = approved
            event = self._approval_event
        if event is not None:
            event.set()

    def _append_round_message(self, message: dict) -> None:
        """HARNESS 每一轮模型消息都先落库再显示。"""
        content = str(message.get("content") or "")
        reasoning = str(message.get("reasoning") or "")
        calls = message.get("tool_calls") or []
        if not (content.strip() or reasoning.strip() or calls):
            return
        saved = self.app.db.add_message(
            self.session_id,
            "assistant",
            content,
            reasoning=reasoning,
            model=str(message.get("model") or self.profile().get("model", "")),
            usage=message.get("usage") or {},
            tool_calls=calls,
        )
        self._messages = self.app.db.messages(self.session_id)
        if saved is not None:
            self._append_message_html(saved)
        self._refresh_branch_bar()
        self._stream_text = ""
        self._stream_reasoning = ""
        self._usage = {}
        self.stream_view.clear()
        self._stream_last_kind = ""

    def _on_stream(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "content":
            piece = event.get("text", "")
            self._stream_text += piece
            self._append_stream_content(piece)
        elif kind == "reasoning":
            piece = event.get("text", "")
            self._stream_reasoning += piece
            self._append_stream_reasoning(piece)
        elif kind == "usage":
            self._usage = event.get("usage") or {}
        elif kind == "error":
            self._stream_error = event.get("message", "错误")
            self._finish()
            return
        elif kind == "retry":
            self.status_label.setText(
                "自动重试 %s/%s（%g 秒后）…"
                % (
                    event.get("attempt", 1),
                    event.get("max", 1),
                    float(event.get("delay", 0) or 0),
                )
            )
            return
        elif kind == "done":
            self._finish()
            return
        elif kind == "assistant":
            message = event.get("message") or {}
            self._append_round_message(message)
            if message.get("tool_calls"):
                self.status_label.setText("模型请求调用工具，等待确认…")
            else:
                self.status_label.setText("正在整理回答…")
            return
        elif kind == "tool_start":
            name = str(event.get("name") or "")
            self.status_label.setText(f"HARNESS · 准备调用 {name}…")
            return
        elif kind == "tool_result":
            name = str(event.get("name") or "")
            saved = self.app.db.add_message(
                self.session_id,
                "tool",
                str(event.get("content") or ""),
                tool_call_id=str(event.get("id") or ""),
                tool_name=name,
            )
            self._messages = self.app.db.messages(self.session_id)
            if saved is not None:
                self._append_message_html(saved)
            self._refresh_branch_bar()
            self.status_label.setText(f"HARNESS · {name} 已返回，继续思考…")
            return
        elif kind == "admin_required":
            if not self._admin_notified:
                self._admin_notified = True
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Warning)
                box.setWindowTitle("需要管理员权限")
                box.setText(harness.ADMIN_MESSAGE)
                box.setInformativeText(
                    "这次操作没有执行。请关闭 Pro，右键用管理员身份运行 run-pro-admin.bat"
                    "（或右键 run-pro-admin.bat → 以管理员身份运行），再重试。"
                )
                box.exec()
            self.status_label.setText("需要管理员权限")
            return
        self.status_label.setText(f"正在生成… {len(self._stream_text)} 字")

    def _finish(self) -> None:
        if not self.busy:
            return
        if getattr(self.app, "_closing", False):
            self.busy = False
            return
        self.busy = False
        self.send_btn.setText("发送")
        self.send_btn.setObjectName("Primary")
        self.send_btn.style().unpolish(self.send_btn)
        self.send_btn.style().polish(self.send_btn)
        content = self._stream_text
        reasoning = self._stream_reasoning
        usage = getattr(self, "_usage", {}) or {}
        error = self._stream_error
        if content.strip() or reasoning.strip():
            self.app.db.add_message(
                self.session_id,
                "assistant",
                content,
                reasoning=reasoning,
                model=self.profile().get("model", ""),
                usage=usage,
            )
        self._stream_text = ""
        self._stream_reasoning = ""
        self._stream_error = ""
        self._usage = {}
        self.stream_view.hide()
        self.stream_view.clear()
        self._messages = self.app.db.messages(self.session_id)
        self._refresh_branch_bar()
        if content.strip() or reasoning.strip():
            last = self._messages[-1] if self._messages else None
            if last is not None:
                self._append_message_html(last)
        if error:
            self.status_label.setText("请求失败")
            self._retry_armed = True
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("请求失败")
            box.setText("请求没有完成，下面保留服务端/网络原话。")
            box.setDetailedText(error)
            box.exec()
        elif self._request_harness and self._admin_notified:
            self.status_label.setText("需要管理员权限")
        elif self.stop_event is not None and self.stop_event.is_set():
            self.status_label.setText("已停止")
        else:
            self.status_label.setText("完成")
        self.stop_event = None
        self.retry_btn.setEnabled(
            bool(self._retry_armed) and not self.busy and self._last_user() is not None
        )
        self.changed.emit(self.session_id)

    def stop(self) -> None:
        if not self.busy:
            return
        if self.stop_event is not None:
            self.stop_event.set()
        with self._approval_lock:
            if self._approval_event is not None:
                self._approval_result = False
                self._approval_event.set()
        self.status_label.setText("正在停止…")


    def _last_user(self) -> tuple[int, dict] | None:
        for message in reversed(self._messages):
            if message.get("role") == "user":
                return int(message["position"]), message
        return None

    def _last_assistant(self) -> tuple[int, dict] | None:
        for message in reversed(self._messages):
            if message.get("role") == "assistant":
                return int(message["position"]), message
        return None

    def copy_last(self) -> None:
        found = self._last_assistant() or self._last_user()
        if found:
            QGuiApplication.clipboard().setText(str(found[1].get("content") or ""))
            self.status_label.setText("已复制")

    def edit_last_user(self) -> None:
        found = self._last_user()
        if not found:
            return
        position, message = found
        self._edit_position = position
        self._edit_parent_id = int(message.get("parent_id") or 0)
        self.editor.setPlainText(str(message.get("content") or ""))
        self.clear_edit_btn.show()
        self.editor.setFocus()
        self.status_label.setText("编辑中，发送后会新建一个分支（原消息保留）")

    def cancel_edit(self) -> None:
        self._edit_position = None
        self._edit_parent_id = 0
        self.editor.clear()
        self.clear_edit_btn.hide()
        self.status_label.setText("")

    def delete_last_turn(self) -> None:
        if self.busy:
            return
        if not QMessageBox.question(
            self, "删除", "删除最后一轮消息？（包括它下面的所有分支）"
        ) == QMessageBox.Yes:
            return
        found = self._last_user()
        if found:
            self.app.db.delete_subtree(self.session_id, int(found[1]["id"]))
            self._messages = self.app.db.messages(self.session_id)
            self._render()
            self.changed.emit(self.session_id)

    def _start_branch_reply(self) -> None:
        """在上一条用户消息之后重新生成：新建一个兄弟分支，旧回复保留。"""
        if self.busy:
            return
        messages = self.app.db.messages(self.session_id)
        if not messages:
            return
        last = messages[-1]
        if last.get("role") == "user":
            # 还没有回复（比如上次失败/停止）：直接在当前节点继续请求
            self._request()
            return
        found = None
        for index in range(len(messages) - 1, -1, -1):
            if messages[index].get("role") == "user":
                found = messages[index]
                break
        if found is None:
            return
        # 把激活叶子退到这条用户消息：接下来的回复会挂在它下面，成为新分支
        self.app.db.set_active_leaf(self.session_id, int(found["id"]))
        self._messages = self.app.db.messages(self.session_id)
        self._render()
        self.status_label.setText("正在生成新分支…")
        self._request()

    def regenerate_last(self) -> None:
        self._start_branch_reply()

    def retry_last(self) -> None:
        self._start_branch_reply()

    def new_branch(self) -> None:
        """＋ 新分支：输入框有内容就作为新分支发出去，空着就重新生成一条新分支回复。"""
        if self.busy:
            return
        if self.editor.toPlainText().strip() or self.attachments:
            last_user = self._last_user()
            self._reply_parent_id = (
                int(last_user[1].get("parent_id") or 0) if last_user else 0
            )
            self.send()
            return
        self._start_branch_reply()

    def fork_last(self) -> None:
        if self.busy:
            return
        self.app.fork_session(self.session_id, len(self._messages))


class SessionPromptDialog(QDialog):
    def __init__(self, tab: "ChatTab"):
        super().__init__(tab)
        self.tab = tab
        self.setWindowTitle("对话提示词")
        self.resize(620, 460)
        layout = QVBoxLayout(self)
        title = QLabel("本对话的系统提示词")
        title.setObjectName("Title")
        layout.addWidget(title)
        hint = QLabel(
            "留空就用配置里的全局提示词；填了以这份为准，作为 system 注入，不进对话历史。"
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.editor = QPlainTextEdit()
        self.editor.setPlainText(str(tab.session().get("system_prompt") or ""))
        layout.addWidget(self.editor, 1)
        row = QHBoxLayout()
        import_btn = QPushButton("从文件导入")
        import_btn.clicked.connect(self._import)
        row.addWidget(import_btn)
        export_btn = QPushButton("导出 (.md)")
        export_btn.clicked.connect(self._export)
        row.addWidget(export_btn)
        clear_btn = QPushButton("清空")
        clear_btn.clicked.connect(self.editor.clear)
        row.addWidget(clear_btn)
        row.addStretch(1)
        layout.addLayout(row)
        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Save).setText(t("保存"))
        buttons.button(QDialogButtonBox.Cancel).setText(t("取消"))
        layout.addWidget(buttons)
        translate_qt_tree(self)

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入提示词",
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
        self.editor.setPlainText(prompt)
        self.setWindowTitle(f"对话提示词 · {name}")

    def _export(self) -> None:
        text = self.editor.toPlainText().strip()
        if not text:
            QMessageBox.information(self, "提示词为空", "当前提示词为空")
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

    def prompt(self) -> str:
        return self.editor.toPlainText().strip()
