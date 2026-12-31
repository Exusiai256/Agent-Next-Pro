from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication, QTextBrowser

from pro.ui.chat import append_html_block


class IncrementalRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_insert_block_matches_full_render(self):
        first = "<div>第一段</div>"
        second = "<div>第二段</div>"
        full = QTextBrowser()
        full.setHtml(f"<body>{first}{second}</body>")
        incremental = QTextBrowser()
        incremental.setHtml(f"<body>{first}</body>")
        append_html_block(incremental, second)
        self.assertEqual(
            incremental.toPlainText().replace("\r\n", "\n"),
            full.toPlainText().replace("\r\n", "\n"),
        )
        self.assertEqual(
            incremental.document().blockCount(), full.document().blockCount()
        )


if __name__ == "__main__":
    unittest.main()
