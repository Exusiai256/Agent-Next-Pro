"""设置页滚动与屏幕适配的测试（原 test_notes.py 保留下来的一部分）。"""
from __future__ import annotations

import shutil
import sys
import unittest
import uuid
from pathlib import Path

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox, QScrollArea, QSpinBox

from pro.db import Database
from pro.ui.main_window import MainWindow, SettingsDialog

class SettingsScrollTests(unittest.TestCase):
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
        self.dialog = SettingsDialog(self.window)
        self.dialog.show()
        self.app.processEvents()

    def tearDown(self):
        self.dialog.reject()
        self.dialog.deleteLater()
        self.window.close()
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _wheel(self, widget, delta=-120):
        pos = widget.mapTo(self.dialog.tabs.currentWidget().viewport(), QPoint(5, 5))
        event = QWheelEvent(
            QPointF(pos),
            QPointF(widget.mapToGlobal(QPoint(5, 5))),
            QPoint(0, 0),
            QPoint(0, delta),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(widget, event)
        self.app.processEvents()

    def test_every_settings_page_is_scrollable(self):
        self.assertEqual(self.dialog.tabs.count(), 5)
        for index in range(self.dialog.tabs.count()):
            page = self.dialog.tabs.widget(index)
            self.assertIsInstance(page, QScrollArea, self.dialog.tabs.tabText(index))
            self.assertTrue(page.widgetResizable())
            self.assertEqual(page.horizontalScrollBarPolicy(), Qt.ScrollBarAlwaysOff)

    def test_dialog_fits_available_screen(self):
        screen = self.dialog.screen() or QApplication.primaryScreen()
        available = screen.availableGeometry()
        self.assertLessEqual(self.dialog.height(), available.height())
        self.assertLessEqual(self.dialog.width(), available.width())
        self.assertGreaterEqual(self.dialog.minimumHeight(), 300)

    def test_connection_page_overflows_and_scrolls(self):
        self.dialog.tabs.setCurrentIndex(0)
        self.app.processEvents()
        area = self.dialog.tabs.currentWidget()
        self.assertGreater(area.verticalScrollBar().maximum(), 0)
        # 滚轮落在“模型”这类下拉框上时，滚的是设置页而不是切换选项
        combo = area.findChild(QComboBox)
        self.assertIsNotNone(combo)
        before_value = combo.currentText()
        before_bar = area.verticalScrollBar().value()
        self._wheel(combo, -120)
        self.assertEqual(combo.currentText(), before_value)
        self.assertGreater(area.verticalScrollBar().value(), before_bar)

    def test_wheel_on_spinbox_and_blank_area_scrolls_page(self):
        self.dialog.tabs.setCurrentIndex(0)
        self.app.processEvents()
        area = self.dialog.tabs.currentWidget()
        bar = area.verticalScrollBar()
        bar.setValue(0)
        spin = area.findChild(QSpinBox)
        self.assertIsNotNone(spin)
        before = spin.value()
        self._wheel(spin, -120)
        self.assertEqual(spin.value(), before)
        self.assertGreater(bar.value(), 0)
        mid = bar.value()
        self._wheel(area.viewport(), -120)
        self.assertGreater(bar.value(), mid)
        # 反向滚轮能滚回去
        self._wheel(spin, 120)
        self.assertLess(bar.value(), bar.maximum())

    def test_wheel_on_expanded_prompt_still_works(self):
        self.dialog.tabs.setCurrentIndex(0)
        self.app.processEvents()
        area = self.dialog.tabs.currentWidget()
        bar = area.verticalScrollBar()
        prompt = self.dialog.prompt
        # 短提示词不会自己滚，滚轮应交给设置页
        bar.setValue(0)
        self._wheel(prompt, -120)
        self.assertGreater(bar.value(), 0)


if __name__ == "__main__":
    unittest.main()
