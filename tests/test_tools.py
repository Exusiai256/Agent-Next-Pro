"""工具箱改版（侧边栏收拢 + 左侧工具列表 + 示例/说明）的测试。"""

from __future__ import annotations

import shutil
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from pro.db import Database  # noqa: E402
from pro import i18n  # noqa: E402
from pro.ui import tools as tools_module  # noqa: E402
from pro.ui.main_window import MainWindow  # noqa: E402
from pro.ui.tools import FEATURES, TOOL_GROUPS, TOOL_HELP, TOOL_PLACEHOLDERS, TOOL_SAMPLES, TOOLS, ToolsDialog  # noqa: E402


class ToolboxGroupingTests(unittest.TestCase):
    def test_every_tool_belongs_to_exactly_one_group(self):
        grouped = [tool for _, items in TOOL_GROUPS for tool in items]
        self.assertEqual(len(grouped), len(TOOLS), "有工具被重复归类或漏掉")
        self.assertEqual(set(grouped), set(TOOLS))
        self.assertEqual(len(set(grouped)), len(TOOLS))

    def test_tool_help_placeholders_samples_and_features(self):
        self.assertEqual(set(TOOL_HELP), set(TOOLS))
        self.assertEqual(set(TOOL_PLACEHOLDERS), set(TOOLS))
        self.assertTrue(set(TOOL_SAMPLES) < set(TOOLS))
        self.assertEqual(set(TOOLS_SAMPLES := set(TOOLS)) - set(TOOL_SAMPLES), {"UUID v4", "随机密码"})
        for name in TOOLS:
            self.assertTrue(TOOL_HELP[name].strip(), name)
            self.assertTrue(TOOL_PLACEHOLDERS[name].strip(), name)
        keys = [key for key, _, _ in FEATURES]
        # 摘要/项目记录已经删除，不再出现在工具箱里
        self.assertEqual(keys, ["media", "usage", "import", "editor"])

    def test_every_sample_runs_and_returns_text(self):
        for name, sample in TOOL_SAMPLES.items():
            if name == "图片转 JSON":
                continue  # 依赖真实图片文件，单独在 UI 里跳过
            result = tools_module.run_tool(name, sample)
            self.assertTrue(str(result).strip(), name)


class ToolboxUiTests(unittest.TestCase):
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
        self.dialog = ToolsDialog(self.window)
        self.dialog.show()
        self.app.processEvents()

    def tearDown(self):
        self.dialog.close()
        self.dialog.deleteLater()
        self.window.close()
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)
        i18n.set_language("zh")

    def _listed_tools(self):
        return [
            self.dialog.tool_list.item(i).data(Qt.UserRole)
            for i in range(self.dialog.tool_list.count())
            if self.dialog.tool_list.item(i).data(Qt.UserRole)
        ]

    def _headers(self):
        return [
            self.dialog.tool_list.item(i).text()
            for i in range(self.dialog.tool_list.count())
            if not self.dialog.tool_list.item(i).data(Qt.UserRole)
        ]

    def test_sidebar_is_trimmed_to_toolbox_and_settings(self):
        sidebar_labels = []
        for button in self.window.findChildren(QPushButton):
            parent = button.parent()
            while parent is not None and getattr(parent, "objectName", lambda: "")() != "Sidebar":
                parent = parent.parent()
            if parent is not None:
                sidebar_labels.append(button.text())
        self.assertEqual(sidebar_labels, ["＋ 新建对话", "工具箱", "设置"])
        for gone in ("媒体生成", "用量统计", "导入对话"):
            self.assertNotIn(gone, sidebar_labels)

    def test_left_list_shows_groups_and_every_tool(self):
        # 列表按分组顺序排列（与 TOOLS 常量顺序不同），但每个工具恰好出现一次
        self.assertEqual(self._listed_tools(), [tool for _, items in TOOL_GROUPS for tool in items])
        self.assertEqual(sorted(self._listed_tools()), sorted(TOOLS))
        self.assertEqual(self._headers(), [name for name, _ in TOOL_GROUPS])
        # 初始选中第一个工具，右侧标题/说明/示例按钮跟上
        self.assertEqual(self.dialog.current_tool(), TOOLS[0])
        self.assertEqual(self.dialog.tool_title.text(), TOOLS[0])
        self.assertEqual(self.dialog.help_label.text(), TOOL_HELP[TOOLS[0]])
        self.assertEqual(self.dialog.group_label.text(), TOOL_GROUPS[0][0])
        self.assertTrue(self.dialog.sample_btn.isVisible())
        # 生成类工具没有示例按钮
        self.assertTrue(self.dialog.select_tool("UUID v4"))
        self.assertFalse(self.dialog.sample_btn.isVisible())
        self.assertEqual(self.dialog.source.placeholderText(), TOOL_PLACEHOLDERS["UUID v4"])

    def test_selecting_tool_updates_title_help_placeholder_and_clears_io(self):
        self.dialog.source.setPlainText("old input")
        self.dialog.output.setPlainText("old output")
        self.assertTrue(self.dialog.select_tool("JWT 解码"))
        self.assertEqual(self.dialog.current_tool(), "JWT 解码")
        self.assertEqual(self.dialog.tool_title.text(), "JWT 解码")
        self.assertEqual(self.dialog.group_label.text(), "编码与解析")
        self.assertIn("不校验签名", self.dialog.help_label.text())
        self.assertIn("三段", self.dialog.source.placeholderText())
        self.assertEqual(self.dialog.source.toPlainText(), "")
        self.assertEqual(self.dialog.output.toPlainText(), "")
        self.assertFalse(self.dialog.select_tool("不存在的工具"))
        self.assertEqual(self.dialog.current_tool(), "JWT 解码")

    def test_clicking_list_row_switches_tool(self):
        item = self.dialog.tool_items["MD5"]
        self.dialog.tool_list.setCurrentItem(item)
        self.app.processEvents()
        self.assertEqual(self.dialog.current_tool(), "MD5")
        self.assertEqual(self.dialog.tool_title.text(), "MD5")
        self.assertIn("32 位", self.dialog.help_label.text())

    def test_select_category_compat_selects_first_tool_of_group(self):
        self.assertTrue(self.dialog.select_category("编码与解析"))
        self.assertEqual(self.dialog.current_tool(), "Base64 编码")
        self.assertTrue(self.dialog.select_category("图片与酒馆"))
        self.assertEqual(self.dialog.current_tool(), "图片转 JSON")
        self.assertTrue(self.dialog.select_category("Base64 解码"))
        self.assertEqual(self.dialog.current_tool(), "Base64 解码")
        self.assertFalse(self.dialog.select_category("不存在"))
        self.assertEqual(self.dialog.visible_tools(), list(TOOLS))

    def test_fill_sample_then_execute(self):
        self.dialog.select_tool("Base64 编码")
        self.dialog.fill_sample()
        self.assertEqual(self.dialog.source.toPlainText(), "hello world")
        self.assertEqual(self.dialog.status.text(), "已填入示例")
        self.dialog.execute()
        self.assertEqual(self.dialog.output.toPlainText(), "aGVsbG8gd29ybGQ=")
        self.assertIn("完成", self.dialog.status.text())

    def test_execute_with_empty_input_auto_uses_sample(self):
        self.dialog.select_tool("JSON 格式化")
        self.dialog.execute()
        self.assertEqual(self.dialog.source.toPlainText(), TOOL_SAMPLES["JSON 格式化"])
        self.assertIn('"name": "Agent Next"', self.dialog.output.toPlainText())
        self.assertIn("完成", self.dialog.status.text())

    def test_generated_tool_without_input_still_works(self):
        self.dialog.select_tool("UUID v4")
        self.dialog.execute()
        self.assertRegex(self.dialog.output.toPlainText().strip(), r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
        self.dialog.select_tool("随机密码")
        self.dialog.execute()
        self.assertEqual(len(self.dialog.output.toPlainText().strip()), 24)

    def test_execute_copy_swap_clear(self):
        self.dialog.select_tool("JSON 格式化")
        self.dialog.source.setPlainText('{"a":1}')
        self.dialog.execute()
        self.assertIn('"a": 1', self.dialog.output.toPlainText())
        self.assertIn("完成", self.dialog.status.text())
        self.dialog.copy_result()
        self.assertIn('"a": 1', QApplication.clipboard().text())
        self.assertEqual(self.dialog.status.text(), "已复制结果")
        self.dialog.swap()
        self.assertIn('"a": 1', self.dialog.source.toPlainText())
        self.assertEqual(self.dialog.output.toPlainText(), "")
        self.dialog.clear()
        self.assertEqual(self.dialog.source.toPlainText(), "")
        self.assertEqual(self.dialog.status.text(), "已清空")
        # 空结果时复制 / 交换给出提示而不是崩溃
        self.dialog.copy_result()
        self.assertEqual(self.dialog.status.text(), "还没有结果")
        self.dialog.swap()
        self.assertEqual(self.dialog.status.text(), "还没有结果")

    def test_execute_error_is_reported_not_raised(self):
        self.dialog.select_tool("JSON 格式化")
        self.dialog.source.setPlainText("{bad json")
        self.dialog.execute()
        self.assertTrue(self.dialog.output.toPlainText().startswith("失败："))
        self.assertEqual(self.dialog.status.text(), "执行失败")
        self.assertEqual(self.dialog.source.toPlainText(), "{bad json")

    def test_switch_tool_after_error_recovers(self):
        self.dialog.select_tool("JSON 格式化")
        self.dialog.source.setPlainText("{bad json")
        self.dialog.execute()
        self.dialog.select_tool("Base64 编码")
        self.assertEqual(self.dialog.output.toPlainText(), "")
        self.assertEqual(self.dialog.status.text(), "输入后点执行")
        self.dialog.fill_sample()
        self.dialog.execute()
        self.assertEqual(self.dialog.output.toPlainText(), "aGVsbG8gd29ybGQ=")

    def test_pro_feature_buttons_emit_and_close_toolbox(self):
        self.assertEqual(
            [button.text() for button in self.dialog.feature_buttons.values()],
            ["媒体生成", "用量统计", "导入对话", "聊天记录编辑器"],
        )
        got = []
        self.dialog.feature_requested.connect(got.append)
        self.dialog.feature_buttons["usage"].click()
        self.app.processEvents()
        self.assertEqual(got, ["usage"])
        self.assertFalse(self.dialog.isVisible())

    def test_whole_feature_card_is_clickable(self):
        # 以前只有标题那几个字能点，卡片空白处和说明文字都没反应；现在整张卡片都能点
        card = self.dialog.feature_cards["media"]
        got = []
        self.dialog.feature_requested.connect(got.append)
        # 点在卡片右下角（说明文字 / 边距区域），不是标题按钮
        QTest.mouseClick(card, Qt.LeftButton, pos=QPoint(card.width() - 8, card.height() - 5))
        self.app.processEvents()
        self.assertEqual(got, ["media"])
        self.assertFalse(self.dialog.isVisible())

    def test_each_feature_card_responds_to_real_mouse_clicks(self):
        for key, card in self.dialog.feature_cards.items():
            dlg = ToolsDialog(self.window)
            dlg.show()
            self.app.processEvents()
            got = []
            dlg.feature_requested.connect(got.append)
            target = dlg.feature_cards[key]
            # 点卡片中间（标题和说明之间），不是按钮本身
            QTest.mouseClick(target, Qt.LeftButton, pos=QPoint(target.width() // 2, target.height() - 6))
            self.app.processEvents()
            self.assertEqual(got, [key], key)
            self.assertFalse(dlg.isVisible(), key)
            dlg.deleteLater()

    def test_clicking_feature_hint_label_and_title_button(self):
        card = self.dialog.feature_cards["usage"]
        hint = card.findChild(QLabel, "ToolFeatureHint")
        self.assertIsNotNone(hint)
        got = []
        self.dialog.feature_requested.connect(got.append)
        # 点说明文字：说明标签不拦截鼠标，事件落到卡片上
        QTest.mouseClick(hint, Qt.LeftButton, pos=QPoint(hint.width() // 2, hint.height() // 2))
        self.app.processEvents()
        self.assertEqual(got, ["usage"])
        # 标题按钮的真实点击依旧有效
        dlg = ToolsDialog(self.window)
        dlg.show()
        self.app.processEvents()
        got2 = []
        dlg.feature_requested.connect(got2.append)
        QTest.mouseClick(dlg.feature_buttons["import"], Qt.LeftButton, pos=QPoint(8, dlg.feature_buttons["import"].height() // 2))
        self.app.processEvents()
        self.assertEqual(got2, ["import"])
        self.assertFalse(dlg.isVisible())
        dlg.deleteLater()

    def test_open_tools_routes_feature_to_main_window_slot(self):
        scheduled = []
        opened = []
        def fake_exec(dialog):
            dialog.feature_buttons["usage"].click()
            return 0
        with mock.patch.object(self.window, "open_usage", lambda: opened.append("usage")):
            with mock.patch.object(tools_module.ToolsDialog, "exec", fake_exec):
                with mock.patch("pro.ui.main_window.QTimer.singleShot", side_effect=lambda ms, fn: scheduled.append(fn)):
                    self.window.open_tools()
        self.assertEqual(len(scheduled), 1)
        scheduled[0]()
        self.assertEqual(opened, ["usage"])
        for key, attr in (("media", "open_media"), ("import", "import_dialog"), ("editor", "open_editor")):
            scheduled.clear()
            with mock.patch.object(self.window, attr, lambda a=attr: opened.append(a)):
                with mock.patch("pro.ui.main_window.QTimer.singleShot", side_effect=lambda ms, fn: scheduled.append(fn)):
                    self.window._run_toolbox_feature(key)
            self.assertEqual(len(scheduled), 1)
            scheduled[0]()
            self.assertEqual(opened[-1], attr)
        # 已删除的功能不再有路由
        scheduled.clear()
        with mock.patch("pro.ui.main_window.QTimer.singleShot", side_effect=lambda ms, fn: scheduled.append(fn)):
            self.window._run_toolbox_feature("notes")
        self.assertEqual(scheduled, [])
        self.assertFalse(hasattr(self.window, "open_notes"))

    def test_open_editor_compat_emits_editor(self):
        got = []
        self.dialog.feature_requested.connect(got.append)
        self.dialog.open_editor()
        self.assertEqual(got, ["editor"])
        self.assertFalse(self.dialog.isVisible())

    def test_english_translation_keeps_tool_names_working(self):
        i18n.set_language("en")
        dialog = ToolsDialog(self.window)
        try:
            self.assertEqual(dialog.feature_buttons["media"].text(), "Media generation")
            self.assertEqual(dialog.tool_title.text(), "JSON 格式化")  # 工具名保持原样
            self.assertIn("JSON", dialog.help_label.text())
            # 右侧界面文字翻译了
            buttons = [b.text() for b in dialog.findChildren(QPushButton)]
            self.assertIn("Run", buttons)
            self.assertIn("Copy result", buttons)
            self.assertIn("Reuse result", buttons)
            self.assertIn("Fill example", buttons)
            self.assertEqual(dialog.group_label.text(), "Text & data")
            dialog.select_tool("Base64 编码")
            dialog.source.setPlainText("hi")
            dialog.execute()
            self.assertEqual(dialog.output.toPlainText(), "aGk=")
        finally:
            dialog.deleteLater()
            i18n.set_language("zh")


if __name__ == "__main__":
    unittest.main()
