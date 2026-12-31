from __future__ import annotations

import os
import shutil
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QMimeData, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from pro.db import Database  # noqa: E402
from pro import harness  # noqa: E402
from pro.ui import main_window as main_window_module  # noqa: E402
from pro.ui import theme  # noqa: E402
from pro.ui.main_window import MainWindow, SettingsDialog  # noqa: E402


class ClipboardAttachTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)
        self.db = Database(self.tmp / "x.db")
        self.db.ensure_default_profile()
        self.window = MainWindow(self.db, self.tmp)
        self.app.processEvents()
        self.tab = self.window.tabs.currentWidget()

    def tearDown(self):
        self.window.close()
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_paste_image(self):
        image = QImage(16, 16, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        self.app.clipboard().setImage(image)
        self.assertTrue(self.tab._clipboard_attach())
        self.assertEqual([a["kind"] for a in self.tab.attachments], ["image"])
        self.assertTrue(self.tab.attachments[0]["data_url"].startswith("data:image/png;base64,"))

    def test_paste_files(self):
        note = self.tmp / "note.txt"
        note.write_text("clipboard text", encoding="utf-8")
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(note))])
        self.app.clipboard().setMimeData(mime)
        self.assertTrue(self.tab._clipboard_attach())
        self.assertEqual(self.tab.attachments[0]["name"], "note.txt")
        self.assertEqual(self.tab.attachments[0]["text"], "clipboard text")


class ThemeAndSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)
        self.db = Database(self.tmp / "x.db")
        self.db.ensure_default_profile()
        self.window = MainWindow(self.db, self.tmp)
        self.app.processEvents()
        self.tab = self.window.tabs.currentWidget()
        self.dialog = SettingsDialog(self.window)
        self.app.processEvents()

    def tearDown(self):
        self.dialog.reject()
        self.window.close()
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _theme_values(self, index):
        self.dialog.theme.blockSignals(True)
        self.dialog.theme.setCurrentIndex(index)
        self.dialog.theme.blockSignals(False)
        return self.dialog.theme.currentData(), self.dialog.theme.currentText()

    def test_builtin_themes_are_distinct_and_complete(self):
        base_keys = set(theme.PALETTES["dark"])
        for name in ("dark", "light", "classic", "pink", "sky"):
            p = theme.palette(name)
            self.assertEqual(base_keys - set(p), set(), name)
            self.assertTrue(p["on_accent"].startswith("#"), name)
            self.assertIn(p["accent"], theme.stylesheet(name))
        self.assertNotEqual(theme.palette("classic")["bg"], theme.palette("pink")["bg"])
        self.assertNotEqual(theme.palette("sky")["bg"], theme.palette("dark")["bg"])
        self.assertNotEqual(theme.palette("pink")["accent"], theme.palette("sky")["accent"])
        data = [key for key, _ in theme.THEME_LABELS]
        for key in ("dark", "classic", "pink", "sky", "custom"):
            self.assertIn(key, data)
        self.assertIn("经典", dict(theme.THEME_LABELS).values())
        self.assertIn("粉色", dict(theme.THEME_LABELS).values())
        self.assertIn("浅蓝", dict(theme.THEME_LABELS).values())

    def test_custom_palette_builder(self):
        dark = theme.build_custom_palette(
            {"bg": "#102030", "panel": "#203040", "text": "#f0f0f0", "accent": "#00cc99"}
        )
        self.assertEqual(set(theme.PALETTES["dark"]) - set(dark), set())
        self.assertEqual(dark["bg"], "#102030")
        self.assertEqual(dark["accent"], "#00cc99")
        self.assertEqual(dark["on_accent"], "#06110f")
        # 亮黄色强调色上用深色字，深色强调色上用白字
        warm = theme.build_custom_palette(
            {"bg": "#fffaf0", "panel": "#fff3dd", "text": "#332211", "accent": "#cc8800"}
        )
        self.assertEqual(warm["on_accent"], "#06110f")
        deep = theme.build_custom_palette(
            {"bg": "#fffaf0", "panel": "#fff3dd", "text": "#332211", "accent": "#224488"}
        )
        self.assertEqual(deep["on_accent"], "#ffffff")
        fallback = theme.palette("custom", {"bg": "not-a-color"})
        self.assertEqual(fallback["bg"], theme.CUSTOM_DEFAULTS["bg"])
        self.assertIn(warm["accent"], theme.stylesheet("custom", {"accent": "#cc8800", "bg": "#fffaf0", "panel": "#fff3dd", "text": "#332211"}))
        self.assertNotIn("None", theme.stylesheet("custom", None))

    def test_theme_combo_lists_presets_and_saves(self):
        labels = [self.dialog.theme.itemText(i) for i in range(self.dialog.theme.count())]
        self.assertIn("经典", labels)
        self.assertIn("粉色", labels)
        self.assertIn("浅蓝", labels)
        self.assertEqual(self._theme_values(0), ("dark", "深色（默认）"))
        self.assertFalse(self.dialog.custom_color_btn.isEnabled())
        index = self.dialog.theme.findData("pink")
        data, text = self._theme_values(index)
        self.assertEqual((data, text), ("pink", "粉色"))
        self.dialog._theme_changed(index)
        self.assertEqual(self.dialog._current_theme(), "pink")
        self.assertFalse(self.dialog.custom_color_btn.isEnabled())
        # 选自定义才让调色盘可用，并且只在取消/保存时落库
        custom_index = self.dialog.theme.findData("custom")
        self.dialog.theme.setCurrentIndex(custom_index)
        self.assertTrue(self.dialog.custom_color_btn.isEnabled())
        self.assertEqual(self.dialog._current_theme(), "custom")
        self.assertIn("自定义配色", self.dialog.theme.currentText())
        custom_index = self.dialog.theme.findData("classic")
        self.dialog.theme.setCurrentIndex(custom_index)
        self.dialog._save()
        self.assertEqual(self.db.get_setting("theme", ""), "classic")

    def test_custom_colors_pick_and_save(self):
        custom_index = self.dialog.theme.findData("custom")
        self.dialog.theme.setCurrentIndex(custom_index)
        chosen = {
            "bg": "#112233",
            "panel": "#223344",
            "text": "#f5f5f5",
            "accent": "#00cc99",
        }

        class _FakePicker:
            colors_changed = mock.MagicMock()

            def __init__(self, parent=None, colors=None):
                self._colors = dict(chosen)
                self.accepted = True

            def colors(self):
                return dict(self._colors)

            def exec(self):
                return QDialog.Accepted if self.accepted else QDialog.Rejected

            def deleteLater(self):
                pass

        with mock.patch.object(main_window_module, "ColorPickerDialog", _FakePicker):
            self.dialog._pick_custom_colors()
        self.assertEqual(self.dialog._custom_colors["bg"], "#112233")
        self.assertEqual(self.dialog._custom_colors["accent"], "#00cc99")
        self.assertEqual(self.db.get_setting("theme_custom", None), None)  # 预览中还没保存
        self.dialog._save()
        self.assertEqual(self.db.get_setting("theme", ""), "custom")
        stored = self.db.get_setting("theme_custom", {})
        self.assertEqual(stored["bg"], "#112233")
        self.assertEqual(stored["text"], "#f5f5f5")
        # 取消调色盘时保持原来的颜色
        before = dict(self.dialog._custom_colors)

        class _CancelPicker(_FakePicker):
            def __init__(self, parent=None, colors=None):
                super().__init__(parent, colors)
                self.accepted = False
                self._colors = {"bg": "#000000", "panel": "#000000", "text": "#ffffff", "accent": "#ff0000"}

        with mock.patch.object(main_window_module, "ColorPickerDialog", _CancelPicker):
            self.dialog._pick_custom_colors()
        self.assertEqual(self.dialog._custom_colors, before)

    def test_cancel_restores_previous_theme(self):
        self.dialog.theme.setCurrentIndex(self.dialog.theme.findData("sky"))
        self.dialog._save()
        self.assertEqual(self.window.theme_name, "dark")  # 没走 open_settings 的刷新
        self.assertEqual(self.db.get_setting("theme", ""), "sky")
        self.dialog2 = SettingsDialog(self.window)
        self.dialog2.theme.setCurrentIndex(self.dialog2.theme.findData("pink"))
        self.assertEqual(self.dialog2.theme.currentData(), "pink")
        self.dialog2.reject()
        self.assertEqual(self.db.get_setting("theme", ""), "sky")
        self.dialog2.deleteLater()

    def test_harness_access_controls_follow_enabled(self):
        self.assertFalse(self.dialog.harness_access_mode.isEnabled())
        self.assertFalse(self.dialog.harness_workspace.isEnabled())
        self.dialog.harness_enabled.setChecked(True)
        self.assertTrue(self.dialog.harness_access_mode.isEnabled())
        self.assertTrue(self.dialog.harness_workspace.isEnabled())
        modes = [self.dialog.harness_access_mode.itemData(i) for i in range(self.dialog.harness_access_mode.count())]
        self.assertEqual(modes, [harness.ACCESS_WORKSPACE, harness.ACCESS_READONLY, harness.ACCESS_FULL])
        labels = [self.dialog.harness_access_mode.itemText(i) for i in range(self.dialog.harness_access_mode.count())]
        self.assertEqual(labels, ["可读全盘 · 只写工作区", "只读全盘", "全部访问权限"])
        self.assertIn("全部访问权限", labels)
        self.assertEqual(self.dialog.harness_workspace.placeholderText(), str(harness.default_workspace()))
        self.assertEqual(self.dialog.harness_access_mode.currentData(), harness.ACCESS_WORKSPACE)
        self.dialog.harness_enabled.setChecked(False)
        self.assertFalse(self.dialog.harness_access_mode.isEnabled())

    def test_settings_full_access_needs_second_confirm(self):
        self.dialog.harness_enabled.setChecked(True)
        full_index = self.dialog.harness_access_mode.findData(harness.ACCESS_FULL)
        self.dialog.harness_access_mode.setCurrentIndex(full_index)
        self.dialog.harness_workspace.setText(str(self.tmp / "ws"))
        with mock.patch.object(main_window_module, "confirm_full_access", return_value=False) as ask, \
                mock.patch.object(main_window_module.QMessageBox, "information") as info:
            self.dialog._save()
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(info.call_count, 1)
        self.assertEqual(self.db.get_setting("harness_access_mode", None), None)
        self.assertEqual(self.db.get_setting("harness_workspace", None), None)
        self.assertEqual(self.dialog.harness_access_mode.currentData(), harness.ACCESS_WORKSPACE)
        # 被拒绝后回到默认权限（可读全盘 · 只写工作区）；再次选全部访问并确认，才真正保存
        self.dialog.harness_access_mode.setCurrentIndex(full_index)
        with mock.patch.object(main_window_module, "confirm_full_access", return_value=True) as ask:
            self.dialog._save()
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(self.db.get_setting("harness_access_mode", ""), harness.ACCESS_FULL)
        self.assertEqual(self.db.get_setting("harness_workspace", ""), str(self.tmp / "ws"))
        self.assertEqual(int(self.db.get_setting("harness_enabled", 0)), 1)

    def test_saved_harness_mode_reaches_chat_tab(self):
        self.tab.harness_check.setChecked(True)
        # 直接写库模拟设置页保存后主窗口刷新
        self.db.set_setting("harness_access_mode", harness.ACCESS_FULL)
        self.tab.refresh_theme()
        self.assertEqual(self.tab.access_combo.currentData(), harness.ACCESS_FULL)
        self.assertIn("全部访问权限", self.tab.status_label.text())

    def test_pro_badge_does_not_open_easter_egg(self):
        """左上角 PRO 徽章只是装饰，不是彩蛋入口。"""
        opened = []
        with mock.patch.object(main_window_module.EasterEggDialog, "exec", lambda d: opened.append(d) or 0):
            for _ in range(6):
                self.assertFalse(hasattr(self.window.pro_badge, "clicked"))
        self.assertEqual(opened, [])
        self.assertFalse(hasattr(self.window, "open_easter_egg_dialog"))

    def test_maker_block_in_settings_opens_easter_egg(self):
        """彩蛋入口：设置 → 关于 → 连点「制作人」那一块 5 次。"""
        dialog = main_window_module.SettingsDialog(self.window)
        self.app.processEvents()
        opened = []
        try:
            with mock.patch.object(
                main_window_module.EasterEggDialog, "exec", lambda d: opened.append(d) or 0
            ):
                for _ in range(5):
                    dialog.maker_block.clicked.emit()
            self.assertEqual(len(opened), 1)
            self.assertIsInstance(opened[0], main_window_module.EasterEggDialog)
            self.assertEqual(opened[0].text(), "\n".join(main_window_module.EASTER_EGG_LINES))
            opened[0].deleteLater()
        finally:
            dialog.reject()
            dialog.deleteLater()

    # ---- 会话内分支 / 调色盘 / 协议风格 / 媒体入口 / 彩蛋赞助商 ----
    def test_branch_chips_switch_reply_branch_without_new_session(self):
        db = self.db
        user = db.add_message(self.tab.session_id, "user", "问题一")
        first = db.add_message(self.tab.session_id, "assistant", "回答一")
        # 重新生成：在同一个用户消息下挂第二条兄弟回复
        second = db.add_message(self.tab.session_id, "assistant", "回答二", parent_id=user["id"])
        self.tab.reload()
        self.app.processEvents()
        messages = self.tab._messages
        self.assertEqual([m["content"] for m in messages], ["问题一", "回答二"])
        self.assertEqual(messages[-1]["branch_count"], 2)
        self.assertEqual([b["label"] for b in messages[-1]["branch_labels"]], ["1", "1-1"])
        self.assertTrue(self.tab.branch_bar.isVisibleTo(self.tab))
        self.assertEqual(len(self.tab._branch_buttons), 2)
        self.assertIn("2 个分支", self.tab.branch_info_label.text())
        # 会话总数不变
        self.assertEqual(len(db.list_sessions()), 1)
        html_text = self.tab.transcript.toHtml()
        self.assertIn("2 个分支", html_text)
        self.assertEqual(self.tab.transcript.toPlainText().count("回答二"), 1)
        # 点击 1 号分支 → 切回第一条回复
        self.tab._branch_buttons[0].click()
        self.app.processEvents()
        self.assertEqual([m["content"] for m in self.tab._messages], ["问题一", "回答一"])
        self.assertEqual(len(db.list_sessions()), 1)
        # 点击 1-1 → 回到第二条
        self.tab._branch_buttons[1].click()
        self.app.processEvents()
        self.assertEqual([m["content"] for m in self.tab._messages], ["问题一", "回答二"])
        # 点 transcript 里的编号链接也能切换
        self.tab._on_anchor_clicked(QUrl(f"branch:{first['id']}"))
        self.app.processEvents()
        self.assertEqual([m["content"] for m in self.tab._messages], ["问题一", "回答一"])
        _ = second

    def test_three_branches_get_incremental_labels(self):
        db = self.db
        user = db.add_message(self.tab.session_id, "user", "问")
        db.add_message(self.tab.session_id, "assistant", "甲")
        db.add_message(self.tab.session_id, "assistant", "乙", parent_id=user["id"])
        db.add_message(self.tab.session_id, "assistant", "丙", parent_id=user["id"])
        self.tab.reload()
        messages = self.tab._messages
        self.assertEqual(messages[-1]["branch_count"], 3)
        self.assertEqual([b["label"] for b in messages[-1]["branch_labels"]], ["1", "1-1", "1-2"])
        self.assertEqual([b.text() for b in self.tab._branch_buttons], ["1", "1-1", "1-2"])
        self.assertEqual(self.tab._branch_buttons[2].objectName(), "BranchChipActive")
        _ = user

    def test_new_branch_without_text_regenerates_as_sibling(self):
        db = self.db
        user = db.add_message(self.tab.session_id, "user", "问题")
        db.add_message(self.tab.session_id, "assistant", "旧回答")
        self.tab.reload()
        self.tab.editor.clear()
        sent = []
        with mock.patch.object(self.tab, "_request", lambda: sent.append(db.active_leaf(self.tab.session_id))):
            self.tab.new_branch()
        # 激活叶子退回用户消息，下一条回复会挂成兄弟分支
        self.assertEqual(sent, [user["id"]])

    def _make_legacy_session(self, count: int = 6) -> int:
        """模拟老版本写入的会话：parent_id 全是 0，只有 position 顺序。"""
        db = self.db
        session = db.create_session("老会话")
        for index in range(count):
            role = "user" if index % 2 == 0 else "assistant"
            db.add_message(session, role, f"第{index}条")
        db.conn.execute("UPDATE messages SET parent_id = 0 WHERE session_id = ?", (session,))
        db.conn.execute("UPDATE sessions SET active_leaf = 0 WHERE id = ?", (session,))
        db.conn.commit()
        return session

    def test_legacy_flat_rows_are_read_back_as_one_line(self):
        """全部 parent_id=0 的老数据要按 position 读成一条直线，而不是只剩最后一条。"""
        db = self.db
        session = self._make_legacy_session(6)
        messages = db.messages(session)
        self.assertEqual([m["content"] for m in messages], [f"第{i}条" for i in range(6)])
        self.assertEqual([m["parent_id"] for m in messages], [0, messages[0]["id"], messages[1]["id"], messages[2]["id"], messages[3]["id"], messages[4]["id"]])
        self.assertTrue(all(m["branch_count"] == 0 for m in messages))
        # 只是读取：数据库里的老数据一个字节都不能变
        stored = db.conn.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE session_id = ? AND parent_id != 0", (session,)
        ).fetchone()["n"]
        self.assertEqual(stored, 0)
        # 在界面里打开这个老会话：没有分支按钮，整条对话的每条都在
        self.tab.session_id = session
        self.tab.reload()
        self.assertEqual(len(self.tab._messages), 6)
        self.assertEqual(self.tab._branch_buttons, [])
        self.assertEqual(self.tab.branch_bar.isVisible(), False)

    def test_legacy_session_new_branch_keeps_history_and_continues(self):
        db = self.db
        session = self._make_legacy_session(6)
        old_last = db.messages(session)[-1]
        # 重新生成最后一条回复：老消息要全部保留可见，新回复挂在最后一条 user 下面
        db.set_active_leaf(session, db.messages(session)[-2]["id"])
        fresh = db.add_message(session, "assistant", "新回复")
        messages = db.messages(session)
        self.assertEqual([m["content"] for m in messages], [f"第{i}条" for i in range(5)] + ["新回复"])
        self.assertEqual(messages[-1]["branch_count"], 2)
        self.assertEqual([b["id"] for b in messages[-1]["branch_labels"]], [old_last["id"], fresh["id"]])
        self.assertEqual([b["label"] for b in messages[-1]["branch_labels"]], ["1", "1-1"])
        # 在新分支上继续下一轮：正常接在后面
        db.add_message(session, "user", "继续问")
        db.add_message(session, "assistant", "继续答")
        messages = db.messages(session)
        self.assertEqual(messages[-3]["content"], "新回复")
        self.assertEqual([m["content"] for m in messages[-2:]], ["继续问", "继续答"])
        # 切回旧分支：看到原来的 6 条，不多不少
        self.assertTrue(db.switch_branch(session, old_last["id"]))
        self.assertEqual([m["content"] for m in db.messages(session)], [f"第{i}条" for i in range(6)])

    def test_legacy_session_delete_last_turn_only_removes_that_turn(self):
        db = self.db
        session = self._make_legacy_session(6)
        last_user = db.messages(session)[-2]
        removed = db.delete_subtree(session, last_user["id"])
        self.assertEqual(removed, 2)
        self.assertEqual([m["content"] for m in db.messages(session)], [f"第{i}条" for i in range(4)])

    def test_new_branch_with_text_creates_sibling_user_message(self):
        db = self.db
        self.tab.profile = lambda: {"id": 1, "base_url": "http://127.0.0.1:1", "api_key": "x", "model": "m"}
        u1 = db.add_message(self.tab.session_id, "user", "原问题")
        a1 = db.add_message(self.tab.session_id, "assistant", "原回答")
        self.tab.reload()
        self.tab.editor.setPlainText("分支问题")
        with mock.patch.object(self.tab, "_request", lambda: None), mock.patch.object(
            main_window_module.QMessageBox, "warning"
        ):
            self.tab.new_branch()
        self.tab.reload()
        contents = [m["content"] for m in self.tab._messages]
        # 新分支从新的用户消息开始，旧分支原样保留
        self.assertEqual(contents, ["分支问题"])
        # 新建的用户消息与「原问题」是兄弟（都挂在 root 下）
        self.assertEqual(self.tab._messages[-1]["parent_id"], 0)
        self.assertEqual(u1["parent_id"], 0)
        # 切回旧分支还能看到原来的问答
        db.switch_branch(self.tab.session_id, a1["id"])
        self.assertEqual([m["content"] for m in db.messages(self.tab.session_id)], ["原问题", "原回答"])

    def test_edit_last_user_creates_branch_instead_of_deleting(self):
        db = self.db
        self.tab.profile = lambda: {"id": 1, "base_url": "http://127.0.0.1:1", "api_key": "x", "model": "m"}
        old_user = db.add_message(self.tab.session_id, "user", "旧问题")
        old_answer = db.add_message(self.tab.session_id, "assistant", "旧回答")
        self.tab.reload()
        self.tab.edit_last_user()
        self.assertEqual(self.tab._edit_parent_id, 0)
        self.assertIn("新建一个分支", self.tab.status_label.text())
        self.tab.editor.setPlainText("新问题")
        with mock.patch.object(self.tab, "_request", lambda: None), mock.patch.object(
            main_window_module.QMessageBox, "warning"
        ):
            self.tab.send()
        self.tab.reload()
        self.assertEqual([m["content"] for m in self.tab._messages], ["新问题"])
        total = db.conn.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE session_id = ?", (self.tab.session_id,)
        ).fetchone()["n"]
        self.assertEqual(total, 3)
        # 旧分支完整保留
        db.switch_branch(self.tab.session_id, old_answer["id"])
        self.assertEqual([m["content"] for m in db.messages(self.tab.session_id)], ["旧问题", "旧回答"])
        self.assertEqual(old_user["parent_id"], 0)

    def test_branch_bar_hidden_without_branches(self):
        self.assertFalse(self.tab.branch_bar.isVisibleTo(self.tab))
        self.assertEqual(self.tab._branch_buttons, [])

    def test_egg_includes_sponsor_info_and_accent_link(self):
        box = main_window_module.EasterEggDialog(self.window)
        try:
            self.assertEqual(box.sponsor_title.text(), "赞助商")
            self.assertEqual(
                [label.text() for label in box.sponsor_labels],
                list(main_window_module.SPONSOR_LINES),
            )
            self.assertIn("FuCube", box.sponsor_labels[0].text())
            self.assertIn("https://fucu.be", box.sponsor_link.text())
            self.assertTrue(box.sponsor_link.openExternalLinks())
            self.assertEqual(box.sponsor_text(), "\n".join(main_window_module.SPONSOR_LINES))
            # 原有六行留言仍在
            self.assertEqual(box.text(), "\n".join(main_window_module.EASTER_EGG_LINES))
        finally:
            box.deleteLater()

    def test_egg_sponsor_link_follows_theme_accent(self):
        self.window.theme_name = "pink"
        box = main_window_module.EasterEggDialog(self.window)
        try:
            pink_accent = theme.palette("pink")["accent"]
            self.assertIn(pink_accent, box.sponsor_link.text())
        finally:
            box.deleteLater()

    def test_settings_has_protocol_style_combo(self):
        combo = self.dialog.api_style
        values = [combo.itemData(i) for i in range(combo.count())]
        self.assertEqual(values, ["openai", "anthropic", "xai"])
        self.assertIn("Claude", combo.itemText(1))
        self.assertEqual(self.dialog._current_api_style(), "openai")
        self.assertTrue(self.dialog.reasoning.isEnabled())
        combo.setCurrentIndex(combo.findData("anthropic"))
        self.assertEqual(self.dialog._current_api_style(), "anthropic")
        self.assertFalse(self.dialog.reasoning.isEnabled())
        self.assertFalse(self.dialog.send_thinking_off.isEnabled())
        self.assertIn("x-api-key", self.dialog.api_style_hint.text())
        combo.setCurrentIndex(combo.findData("xai"))
        self.assertEqual(self.dialog._current_api_style(), "xai")
        self.assertTrue(self.dialog.reasoning.isEnabled())

    def test_preset_sets_base_model_and_protocol_style(self):
        self.dialog.preset.setCurrentText("Claude (Anthropic)")
        self.assertEqual(self.dialog.base.text(), "https://api.anthropic.com")
        self.assertEqual(self.dialog.model.text(), "claude-sonnet-4-5")
        self.assertEqual(self.dialog._current_api_style(), "anthropic")
        self.dialog.preset.setCurrentText("xAI (Grok)")
        self.assertEqual(self.dialog.base.text(), "https://api.x.ai/v1")
        self.assertEqual(self.dialog.model.text(), "grok-4")
        self.assertEqual(self.dialog._current_api_style(), "xai")
        self.dialog.preset.setCurrentText("DeepSeek")
        self.assertEqual(self.dialog._current_api_style(), "openai")

    def test_saving_claude_profile_persists_protocol_style(self):
        self.dialog.preset.setCurrentText("Claude (Anthropic)")
        self.dialog.name.setText("Claude Pro")
        self.dialog.key.setText("sk-ant-test")
        self.dialog._save()
        saved = [p for p in self.db.list_profiles() if p["name"] == "Claude Pro"]
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["api_style"], "anthropic")
        self.assertEqual(saved[0]["base_url"], "https://api.anthropic.com")
        # 重新打开设置时能读回协议风格
        again = SettingsDialog(self.window)
        try:
            again.profile_combo.setCurrentIndex(again.profile_combo.findData(saved[0]["id"]))
            self.app.processEvents()
            self.assertEqual(again._current_api_style(), "anthropic")
            self.assertEqual(again.preset.currentText(), "Claude (Anthropic)")
        finally:
            again.reject()
            again.deleteLater()

    def test_main_window_has_media_entry(self):
        labels = [button.text() for button in self.window.findChildren(main_window_module.QPushButton)]
        # 侧边栏收拢为「工具箱」「设置」；媒体生成收进工具箱的 Pro 功能页
        self.assertIn("工具箱", labels)
        self.assertIn("设置", labels)
        self.assertNotIn("媒体生成", labels)
        toolbox = self.window.open_tools_for_test()
        try:
            self.assertIn("media", toolbox.feature_buttons)
            self.assertEqual(toolbox.feature_buttons["media"].text(), "媒体生成")
        finally:
            toolbox.deleteLater()
        dialog = self.window.open_media_for_test()
        try:
            self.assertIn("媒体生成", dialog.windowTitle())
        finally:
            dialog.reject()
            dialog.deleteLater()

    def test_color_picker_dialog_slots_and_optional_colors(self):
        from pro.ui.color_picker import ColorPickerDialog

        picker = ColorPickerDialog(self.window, {"bg": "#102030"})
        try:
            self.assertEqual(len(picker._swatches), 24)
            slots = [picker.slot_combo.itemData(i) for i in range(picker.slot_combo.count())]
            self.assertEqual(slots[:4], ["bg", "panel", "text", "accent"])
            self.assertEqual(set(slots[4:]), {"user", "ai", "danger", "code_bg"})
            # 默认停在 accent 槽，输入框改色
            picker.hex_edit.setText("#112233")
            picker._hex_committed()
            self.assertEqual(picker.colors()["accent"], "#112233")
            self.assertFalse(picker.set_slot_color("not-a-color"))
            # 切到主槽 bg
            picker.slot_combo.setCurrentIndex(picker.slot_combo.findData("bg"))
            picker.hex_edit.setText("#112233")
            picker._hex_committed()
            self.assertEqual(picker.colors()["bg"], "#112233")
            # 切到可选槽位 user，覆盖自动推导出来的颜色
            picker.slot_combo.setCurrentIndex(picker.slot_combo.findData("user"))
            picker.hex_edit.setText("#aa5500")
            picker._hex_committed()
            colors = picker.colors()
            self.assertEqual(colors["user"], "#aa5500")
            palette = theme.palette("custom", colors)
            self.assertEqual(palette["user"], "#aa5500")
            self.assertEqual(palette["bg"], "#112233")
            picker._reset()
            reset_colors = picker.colors()
            self.assertEqual(reset_colors["bg"], theme.CUSTOM_DEFAULTS["bg"])
            # 可选槽位重置后不再覆盖推导色（要么缺省，要么等于推导值）
            derived = theme.build_custom_palette(reset_colors)["user"]
            self.assertEqual(reset_colors.get("user", derived), derived)
        finally:
            picker.reject()
            picker.deleteLater()

    def test_optional_custom_colors_override_derived(self):
        colors = {
            "bg": "#101820", "panel": "#18222c", "text": "#eef4fa", "accent": "#33bbaa",
            "user": "#ff8800", "ai": "#00ddaa", "danger": "#ff2244", "code_bg": "#05070a",
        }
        p = theme.palette("custom", colors)
        self.assertEqual(p["user"], "#ff8800")
        self.assertEqual(p["ai"], "#00ddaa")
        self.assertEqual(p["danger"], "#ff2244")
        self.assertEqual(p["code_bg"], "#05070a")
        self.assertIn("#ff2244", theme.stylesheet("custom", colors))
        self.assertEqual(
            theme.build_custom_palette(
                {"bg": "#f0f0f0", "panel": "#ffffff", "text": "#111111", "accent": "#ffdd55"}
            )["on_accent"],
            "#06110f",
        )
        _ = p["user"], p["ai"], p["code_bg"]
        self.assertEqual(theme.normalize_hex("abc"), "#aabbcc")
        self.assertEqual(theme.normalize_hex("#AABBCC"), "#aabbcc")
        self.assertEqual(theme.normalize_hex("zzz", "#000000"), "#000000")


if __name__ == "__main__":
    unittest.main()
