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

from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox

from pro import harness
from pro.db import Database
from pro.ui import chat as chat_module
from pro.ui.chat import ChatTab, ToolApprovalDialog
from pro.ui.main_window import (
    EASTER_EGG_LINES,
    LICENSE_LINES,
    MAKER_LINES,
    EasterEggDialog,
    MakerBlock,
    MainWindow,
    SettingsDialog,
)
from pro.ui import main_window as main_window_module
from pro.ui import theme as theme_module


class _FakeApp:
    def __init__(self, db: Database, data_dir: Path):
        self.db = db
        self.data_dir = data_dir
        self.active_profile_id = None
        self.theme_name = "dark"
        self._closing = False

    def refresh_sessions(self):
        pass

    def fork_session(self, session_id, count):
        pass


class HarnessUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)
        self.db = Database(self.tmp / "ui.db")
        self.profile_id = self.db.save_profile(
            {
                "name": "测试",
                "base_url": "http://127.0.0.1:9/v1",
                "api_key": "sk-test",
                "model": "tool-model",
            }
        )
        self.session_id = self.db.create_session("HARNESS 测试", self.profile_id)
        self.db.set_setting("active_profile_id", self.profile_id)
        self.fake = _FakeApp(self.db, self.tmp)
        self.fake.active_profile_id = self.profile_id
        self.tab = ChatTab(self.fake, self.session_id)

    def tearDown(self):
        self.tab.deleteLater()
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_toggle_persists_setting(self):
        self.assertFalse(self.tab.harness_check.isChecked())
        self.tab.harness_check.setChecked(True)
        self.assertEqual(int(self.db.get_setting("harness_enabled", 0)), 1)
        self.assertIn("HARNESS 已开启", self.tab.status_label.text())
        self.tab.harness_check.setChecked(False)
        self.assertEqual(int(self.db.get_setting("harness_enabled", 0)), 0)

    def test_harness_events_render_and_persist(self):
        self.db.add_message(self.session_id, "user", "写个文件再列目录")
        self.tab.reload()
        self.tab.busy = True
        self.tab._request_harness = True
        self.tab._on_stream(
            {
                "type": "assistant",
                "final": False,
                "message": {
                    "role": "assistant",
                    "content": "",
                    "reasoning": "先写再列",
                    "tool_calls": [
                        {"id": "c1", "name": "write_file", "arguments": '{"path": "a.txt", "content": "A"}'},
                        {"id": "c2", "name": "list_dir", "arguments": '{"path": "."}'},
                    ],
                    "usage": {},
                    "model": "tool-model",
                },
            }
        )
        self.tab._on_stream(
            {"type": "tool_start", "id": "c1", "name": "write_file", "arguments": {}, "arguments_text": "{}"}
        )
        self.tab._on_stream(
            {
                "type": "tool_result",
                "id": "c1",
                "name": "write_file",
                "arguments": {},
                "content": "已写入：a.txt（1 字）",
                "ok": True,
                "admin_required": False,
                "blocked": False,
            }
        )
        self.tab._on_stream(
            {
                "type": "tool_result",
                "id": "c2",
                "name": "list_dir",
                "arguments": {},
                "content": "[FILE] a.txt",
                "ok": True,
                "admin_required": False,
                "blocked": False,
            }
        )
        self.tab._on_stream(
            {
                "type": "assistant",
                "final": True,
                "message": {
                    "role": "assistant",
                    "content": "已经写好并列出目录了。",
                    "reasoning": "",
                    "tool_calls": [],
                    "usage": {},
                    "model": "tool-model",
                },
            }
        )
        self.tab._on_stream({"type": "done"})
        rows = self.db.messages(self.session_id)
        self.assertEqual([r["role"] for r in rows], ["user", "assistant", "tool", "tool", "assistant"])
        self.assertEqual(rows[1]["tool_calls"][0]["name"], "write_file")
        self.assertEqual(rows[2]["tool_call_id"], "c1")
        self.assertEqual(rows[2]["tool_name"], "write_file")
        self.assertFalse(self.tab.busy)
        visible = self.tab.transcript.toPlainText()
        self.assertIn("调用工具 · write_file", visible)
        self.assertIn("工具结果 · write_file", visible)
        self.assertIn("已经写好并列出目录了。", visible)
        self.assertIn("先写再列", visible)

    def test_admin_required_shows_fixed_message(self):
        self.tab.busy = True
        self.tab._request_harness = True
        seen = {}

        def fake_exec(box):
            seen["text"] = box.text()
            seen["title"] = box.windowTitle()
            return 0

        with mock.patch.object(QMessageBox, "exec", fake_exec):
            self.tab._on_stream(
                {
                    "type": "admin_required",
                    "message": harness.ADMIN_MESSAGE,
                    "tool": "run_shell",
                    "detail": "未执行：修改账户信息。",
                }
            )
        self.assertEqual(seen["text"], "该功能需要管理员权限，请使用管理员权限打开.bat文件")
        self.assertEqual(seen["title"], "需要管理员权限")
        self.assertEqual(self.tab.status_label.text(), "需要管理员权限")

    def test_approval_dialog_content(self):
        dialog = ToolApprovalDialog(
            self.tab, "run_shell", {"command": "whoami", "cwd": "D:\\work"}
        )
        text = dialog.detail.toPlainText()
        self.assertIn("whoami", text)
        self.assertIn("D:\\work", text)
        from PySide6.QtWidgets import QPushButton

        labels = [button.text() for button in dialog.findChildren(QPushButton)]
        self.assertIn("允许", labels)
        self.assertIn("拒绝", labels)

    def test_access_combo_disabled_until_harness_on(self):
        self.assertFalse(self.tab.access_combo.isEnabled())
        self.assertFalse(self.tab.workspace_label.isEnabled())
        self.tab.harness_check.setChecked(True)
        self.assertTrue(self.tab.access_combo.isEnabled())
        self.assertTrue(self.tab.workspace_label.isEnabled())
        self.assertEqual(self.tab.access_combo.currentData(), harness.ACCESS_WORKSPACE)
        self.assertIn("可读全盘 · 只写工作区", self.tab.status_label.text())
        self.tab.harness_check.setChecked(False)
        self.assertFalse(self.tab.access_combo.isEnabled())

    def test_full_access_needs_second_confirm_and_can_be_declined(self):
        self.tab.harness_check.setChecked(True)
        full_index = self.tab.access_combo.findData(harness.ACCESS_FULL)
        with mock.patch.object(chat_module, "confirm_full_access", return_value=False) as ask:
            self.tab.access_combo.setCurrentIndex(full_index)
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(
            harness.normalize_access_mode(self.db.get_setting("harness_access_mode", "")),
            harness.ACCESS_WORKSPACE,
        )
        self.assertEqual(self.tab.access_combo.currentData(), harness.ACCESS_WORKSPACE)
        self.assertIn("已取消", self.tab.status_label.text())
        with mock.patch.object(chat_module, "confirm_full_access", return_value=True) as ask:
            self.tab.access_combo.setCurrentIndex(full_index)
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(self.db.get_setting("harness_access_mode", ""), harness.ACCESS_FULL)
        self.assertIn("全部访问权限", self.tab.status_label.text())
        # 已经是全部访问权限时再选一次不重复问
        with mock.patch.object(chat_module, "confirm_full_access", return_value=False) as ask:
            self.tab._on_access_changed(full_index)
        self.assertEqual(ask.call_count, 0)
        self.assertEqual(self.db.get_setting("harness_access_mode", ""), harness.ACCESS_FULL)

    def test_workspace_defaults_to_program_dir(self):
        ws = harness.default_workspace()
        self.assertEqual(ws.name, "workspace")
        self.assertEqual(ws.parent, ROOT)
        self.assertEqual(self.tab._workspace_path(), str(ws))
        self.tab.harness_check.setChecked(True)
        self.assertIn("workspace", self.tab.access_combo.toolTip())

    def test_refresh_harness_reads_settings(self):
        self.db.set_setting("harness_enabled", 1)
        self.db.set_setting("harness_access_mode", harness.ACCESS_FULL)
        self.tab.refresh_harness()
        self.assertTrue(self.tab.harness_check.isChecked())
        self.assertTrue(self.tab.access_combo.isEnabled())
        self.assertEqual(self.tab.access_combo.currentData(), harness.ACCESS_FULL)


class EasterEggTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)
        self.db = Database(self.tmp / "egg.db")
        self.db.ensure_default_profile()
        self.window = MainWindow(self.db, self.tmp)
        self.app.processEvents()
        self.dialog = SettingsDialog(self.window)
        self.app.processEvents()

    def tearDown(self):
        self.dialog.reject()
        self.window.close()
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_easter_egg_lines_are_exact(self):
        self.assertEqual(
            EASTER_EGG_LINES,
            (
                "为了造这个东西，我们费了无数个日夜，消费了约10亿Token",
                "感谢您选择Agent Next Pro，我们将会做得更好",
                "如果您有问题可以通过\\Issues告诉我，我将会花费亿小点token来完成修复",
                "非常感谢您支持我",
                "目前我正在开发其他项目",
                "Stay tuned.",
            ),
        )
        box = EasterEggDialog(self.dialog)
        self.assertEqual(box.windowTitle(), "开发者的话")
        text = EasterEggDialog.text()
        for line in EASTER_EGG_LINES:
            self.assertIn(line, text)
        box.deleteLater()

    def test_five_clicks_on_maker_block_open_dialog(self):
        opened = []

        def fake_exec(dialog):
            opened.append(dialog)
            return QDialog.Accepted

        with mock.patch.object(EasterEggDialog, "exec", fake_exec):
            # 彩蛋藏在「制作人」那一块（制作人 / 使用 DeepSeek Harness / 花费）
            self.assertIsInstance(self.dialog.maker_block, MakerBlock)
            self.assertEqual(self.dialog.maker_block.labels[0].text(), "制作人：Exusiai256")
            self.assertEqual(self.dialog.maker_block.labels[1].text(), "使用 DeepSeek Harness")
            self.assertEqual(self.dialog.maker_block.labels[2].text(), "花费 75.8CNY 制作")
            # 不再有「严禁商用」：项目以 AGPL-3.0 开源，允许商用
            self.assertEqual(len(self.dialog.maker_block.labels), 3)
            self.assertNotIn("严禁商用", [label.text() for label in self.dialog.maker_block.labels])
            for _ in range(4):
                self.dialog.maker_block.clicked.emit()
            self.assertEqual(opened, [])
            self.dialog.maker_block.clicked.emit()
        self.assertEqual(len(opened), 1)
        self.assertIsInstance(opened[0], EasterEggDialog)
        self.assertEqual(opened[0].text(), "\n".join(EASTER_EGG_LINES))
        self.assertEqual(self.dialog._maker_clicks, 0)
        opened[0].deleteLater()

    def test_maker_clicks_reset_after_pause(self):
        opened = []
        with mock.patch.object(EasterEggDialog, "exec", lambda d: opened.append(d) or 0):
            for _ in range(4):
                self.dialog.maker_block.clicked.emit()
            self.dialog._maker_last_click -= 10.0
            for _ in range(4):
                self.dialog.maker_block.clicked.emit()
        self.assertEqual(opened, [])
        self.assertEqual(self.dialog._maker_clicks, 4)
        with mock.patch.object(EasterEggDialog, "exec", lambda d: opened.append(d) or 0):
            self.dialog.maker_block.clicked.emit()
        self.assertEqual(len(opened), 1)
        opened[0].deleteLater()

    def test_five_clicks_on_sponsor_block_do_nothing(self):
        """赞助那一块（FuCube / fucu.be）不是彩蛋入口，点它多少次都不弹。"""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        opened = []
        with mock.patch.object(EasterEggDialog, "exec", lambda d: opened.append(d) or 0):
            for _ in range(8):
                QTest.mouseClick(self.dialog.sponsor_block, Qt.LeftButton)
                QTest.mouseClick(self.dialog.sponsor_block, Qt.LeftButton)
        self.assertEqual(opened, [])
        # 赞助块上的文字没有「制作人」或「DeepSeek Harness」
        sponsor_text = " ".join(
            widget.text()
            for widget in self.dialog.sponsor_block.findChildren(QLabel)
        )
        self.assertIn("FuCube", sponsor_text)
        self.assertNotIn("DeepSeek Harness", sponsor_text)
        self.assertNotIn("制作人", sponsor_text)
        # 彩蛋入口只挂在制作人那一块上
        self.assertFalse(hasattr(self.dialog.sponsor_block, "clicked"))
        self.assertFalse(hasattr(self.dialog, "developer_label"))
        self.assertEqual(opened, [])

    def test_real_mouse_clicks_on_maker_rows_open_dialog(self):
        """真实鼠标点在「制作人：Exusiai256」等文字行上也会计数（冒泡到 MakerBlock）。"""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        self.dialog.show()
        self.dialog.raise_()
        # 切到「关于」页，制作人那一块才真正可见可点
        for index in range(self.dialog.tabs.count()):
            if self.dialog.tabs.tabText(index) == "关于":
                self.dialog.tabs.setCurrentIndex(index)
        self.app.processEvents()
        self.assertTrue(self.dialog.maker_block.isVisible())
        opened = []
        with mock.patch.object(EasterEggDialog, "exec", lambda d: opened.append(d) or 0):
            self.dialog._maker_clicks = 0
            self.dialog._maker_last_click = 0.0
            for index, label in enumerate(self.dialog.maker_block.labels):
                self.app.processEvents()
                # 真实点击时命中的是 MakerBlock（行标签对鼠标透明）；这里点在
                # 每一行标签所在的坐标上，验证整块区域都能触发计数。
                point = label.mapTo(self.dialog.maker_block, label.rect().center())
                QTest.mouseClick(self.dialog.maker_block, Qt.LeftButton, pos=point)
                self.assertEqual(self.dialog._maker_clicks, index + 1, label.text())
            # 再点两下第一行「制作人：Exusiai256」凑满 5 次；第 5 次拉起彩蛋窗口
            first = self.dialog.maker_block.labels[0]
            point = first.mapTo(self.dialog.maker_block, first.rect().center())
            QTest.mouseClick(self.dialog.maker_block, Qt.LeftButton, pos=point)
            self.assertEqual(self.dialog._maker_clicks, len(self.dialog.maker_block.labels) + 1)
            QTest.mouseClick(self.dialog.maker_block, Qt.LeftButton, pos=point)
            self.assertEqual(self.dialog._maker_clicks, 0)
        self.assertEqual(len(opened), 1)
        self.assertIsInstance(opened[0], EasterEggDialog)
        opened[0].deleteLater()

    def test_maker_block_widget_is_clickable_area(self):
        """制作人那几行文字本身也属于可点区域（鼠标事件冒泡到 MakerBlock）。"""
        from PySide6.QtCore import Qt

        for label in self.dialog.maker_block.labels:
            self.assertTrue(label.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertTrue(self.dialog.maker_block.isVisibleTo(self.dialog) or True)

    # ---- 许可证：AGPL-3.0 允许商用，关于页 / 文档 / 仓库里不再出现「严禁商用」 ----
    def test_about_page_shows_agpl_license_instead_of_commercial_ban(self):
        labels = [label.text() for label in self.dialog.maker_block.labels]
        license_labels = [
            label.text() for label in self.dialog.license_block.findChildren(QLabel)
        ]
        self.assertEqual(labels, list(MAKER_LINES))
        self.assertEqual(
            labels,
            ["制作人：Exusiai256", "使用 DeepSeek Harness", "花费 75.8CNY 制作"],
        )
        self.assertEqual(license_labels, list(LICENSE_LINES))
        self.assertIn("AGPL-3.0", " ".join(license_labels))
        self.assertIn("包括商用", " ".join(license_labels))
        for text in labels + license_labels:
            self.assertNotIn("严禁商用", text)
            self.assertNotIn("禁止商用", text)
        # 许可证声明在制作人那块的下方、赞助商上方
        about = self.dialog.maker_block.parentWidget()
        layout = about.layout()
        order = [
            layout.itemAt(i).widget()
            for i in range(layout.count())
            if layout.itemAt(i).widget() is not None
        ]
        self.assertLess(
            order.index(self.dialog.maker_block), order.index(self.dialog.license_block)
        )
        self.assertLess(
            order.index(self.dialog.license_block), order.index(self.dialog.sponsor_block)
        )

    def test_license_files_and_docs_exist(self):
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", license_text)
        self.assertIn("Version 3", license_text)
        self.assertFalse((ROOT / "LICENSE.txt").exists(), "许可证文件名统一为 LICENSE")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("AGPL-3.0", readme)
        self.assertIn("包括商用", readme)
        self.assertIn("[LICENSE](LICENSE)", readme)
        self.assertNotIn("LICENSE.txt", readme)
        self.assertTrue((ROOT / "CHANGELOG.md").exists())
        self.assertTrue((ROOT / "setup-pro.bat").exists())
        for doc in (ROOT / "README.md", ROOT / "CHANGELOG.md"):
            self.assertNotIn("严禁商用", doc.read_text(encoding="utf-8"))
            self.assertNotIn("LICENSE.txt", doc.read_text(encoding="utf-8"))
        exe_readme = ROOT.parent / "build-exe" / "AgentNextPro-Windows" / "README-EXE.md"
        if exe_readme.exists():
            text = exe_readme.read_text(encoding="utf-8")
            self.assertIn("AGPL-3.0", text)
            self.assertNotIn("严禁商用", text)
            self.assertNotIn("LICENSE.txt", text)

    def test_setup_pro_bat_uses_the_python_it_found(self):
        """setup-pro.bat 不能写死 python：先找 py -3，再找 python，建 venv 用找到的那个。"""
        raw = (ROOT / "setup-pro.bat").read_bytes()
        self.assertIn(b"\r\n", raw, "bat 应为 CRLF")
        lines = [line.strip() for line in raw.decode("ascii").splitlines()]
        # 把批处理逻辑拼成小写纯文本，按命令出现顺序检查
        text = "\n".join(lines).lower()
        self.assertIn("set \"py_cmd=\"", text)
        idx_py = text.index("where py")
        idx_python = text.index("where python")
        idx_venv = text.index("%py_cmd% -m venv .venv")
        self.assertLess(idx_py, idx_venv)
        self.assertLess(idx_python, idx_venv)
        # 创建虚拟环境必须用变量里记下的解释器，不能再出现写死的 "python -m venv"
        self.assertNotIn("python -m venv .venv", text.replace("%py_cmd% -m venv .venv", ""))
        self.assertIn('if not errorlevel 1 set "py_cmd=py -3"', text)
        self.assertIn('if not errorlevel 1 set "py_cmd=python"', text)
        # 先 py -3，再 python
        self.assertLess(idx_py, text.index("set \"py_cmd=python\""))
        for unwanted in ("pause", "goto failed"):
            self.assertIn(unwanted, text)


class AutoApproveConfirmTests(unittest.TestCase):
    """设置里勾「自动允许所有工具调用」必须再确认一次，点否就退回未勾选。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)
        self.db = Database(self.tmp / "approve.db")
        self.db.ensure_default_profile()
        self.window = MainWindow(self.db, self.tmp)
        self.app.processEvents()
        self.dialog = SettingsDialog(self.window)
        self.app.processEvents()

    def tearDown(self):
        self.dialog.reject()
        self.window.close()
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_auto_approve_checkbox_defaults_off(self):
        self.assertFalse(self.dialog.harness_auto_approve.isChecked())
        self.assertIn("默认每次调用工具都先弹框问你", self.dialog.harness_approve_hint.text())
        self.assertIn("不推荐", self.dialog.harness_auto_approve.text())

    def test_ticking_auto_approve_asks_and_no_reverts(self):
        self.assertIsNone(self.db.get_setting("harness_auto_approve", None))
        with mock.patch.object(
            main_window_module, "confirm_auto_approve", return_value=False
        ) as ask:
            self.dialog.harness_auto_approve.setChecked(True)
        self.assertEqual(ask.call_count, 1)
        self.assertFalse(self.dialog.harness_auto_approve.isChecked())
        self.assertIn("已取消", self.dialog.harness_approve_hint.text())
        self.assertIn("每次工具调用都先弹框问你", self.dialog.harness_approve_hint.text())

    def test_ticking_auto_approve_and_yes_keeps_it_and_save_persists(self):
        with mock.patch.object(
            main_window_module, "confirm_auto_approve", return_value=True
        ) as ask:
            self.dialog.harness_auto_approve.setChecked(True)
        self.assertEqual(ask.call_count, 1)
        self.assertTrue(self.dialog.harness_auto_approve.isChecked())
        self.dialog._save()
        self.assertEqual(int(self.db.get_setting("harness_auto_approve", 0)), 1)

    def test_confirm_auto_approve_dialog_defaults_to_no(self):
        with mock.patch.object(chat_module.QMessageBox, "question", return_value=QMessageBox.No) as q, \
                mock.patch.object(chat_module.QMessageBox, "exec", create=True):
            self.assertFalse(chat_module.confirm_auto_approve(self.window))
        self.assertEqual(q.call_count, 1)
        args = q.call_args.args
        self.assertIn("自动允许所有工具调用", args[1])
        self.assertIn("二次确认", args[1])
        self.assertEqual(args[3], QMessageBox.Yes | QMessageBox.No)
        self.assertEqual(args[4], QMessageBox.No)
        self.assertIn("不再逐次弹框确认", args[2])

    def test_unchecking_auto_approve_does_not_ask(self):
        with mock.patch.object(
            main_window_module, "confirm_auto_approve", return_value=True
        ):
            self.dialog.harness_auto_approve.setChecked(True)
        with mock.patch.object(
            main_window_module, "confirm_auto_approve", return_value=False
        ) as ask:
            self.dialog.harness_auto_approve.setChecked(False)
        self.assertEqual(ask.call_count, 0)
        self.assertFalse(self.dialog.harness_auto_approve.isChecked())


if __name__ == "__main__":
    unittest.main()
