from __future__ import annotations

import os
import shutil
import sys
import unittest
import uuid
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pro.office_text import extract_office_text  # noqa: E402
from pro.prompt_import import extract_prompt  # noqa: E402


DOCX_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:r><w:t>第一段</w:t></w:r></w:p>
    <w:p><w:r><w:t>第二段</w:t></w:r></w:p>
  </w:body>
</w:document>
"""

SHARED_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <si><t>姓名</t></si><si><t>年龄</t></si><si><t>张三</t></si>
</sst>
"""

SHEET_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row>
    <row><c t="s"><v>2</v></c><c><v>18</v></c></row>
  </sheetData>
</worksheet>
"""

SLIDE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
       xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <p:cSld><p:spTree>
    <p:sp><p:txBody><a:p><a:r><a:t>标题页</a:t></a:r></a:p></p:txBody></p:sp>
  </p:spTree></p:cSld>
</p:sld>
"""


class OfficeTextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _docx(self) -> Path:
        path = self.tmp / "a.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", DOCX_XML)
        return path

    def _xlsx(self) -> Path:
        path = self.tmp / "b.xlsx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("xl/sharedStrings.xml", SHARED_XML)
            archive.writestr("xl/worksheets/sheet1.xml", SHEET_XML)
        return path

    def _pptx(self) -> Path:
        path = self.tmp / "c.pptx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("ppt/slides/slide1.xml", SLIDE_XML)
        return path

    def test_docx(self):
        text = extract_office_text(self._docx())
        self.assertIn("第一段", text)
        self.assertIn("第二段", text)

    def test_xlsx(self):
        text = extract_office_text(self._xlsx())
        self.assertIn("姓名", text)
        self.assertIn("张三", text)
        self.assertIn("18", text)

    def test_pptx(self):
        text = extract_office_text(self._pptx())
        self.assertIn("标题页", text)

    def test_prompt_from_docx(self):
        prompt, name = extract_prompt(self._docx())
        self.assertEqual(name, "a")
        self.assertIn("第一段", prompt)

    def test_broken_office_returns_empty(self):
        bad = self.tmp / "bad.docx"
        bad.write_bytes(b"not a zip")
        self.assertEqual(extract_office_text(bad), "")
        with self.assertRaises(ValueError):
            extract_prompt(bad)


if __name__ == "__main__":
    unittest.main()
