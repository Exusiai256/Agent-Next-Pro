"""Pro 专用 OOBE 的测试：只认 Pro、不覆盖 data、复制 payload 后落 Pro 的 oobe.json。

所有写入都发生在 tests/_tmp/<uuid> 下，不碰用户真实的 data/ 或 agent-next-pro/data。
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
import unittest
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_oobe():
    path = ROOT / "oobe" / "oobe.py"
    spec = importlib.util.spec_from_file_location(f"pro_oobe_{uuid.uuid4().hex}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class OobeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.oobe = _load_oobe()

    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _payload(self, project: Path, files: dict[str, str]) -> Path:
        project.mkdir(parents=True, exist_ok=True)
        payload = project / "payload.zip"
        with zipfile.ZipFile(payload, "w") as archive:
            for name, text in files.items():
                archive.writestr(name, text)
        return payload

    def test_detect_product_is_pro_only(self):
        self.assertEqual(self.oobe.PRODUCT_NAME, "Agent Next Pro")
        app = self.oobe.Oobe(self.tmp / "data", self.tmp)
        try:
            # 即使目录里有 Flash 的痕迹，也只认 Pro
            (self.tmp / "AgentNextFlash").mkdir(exist_ok=True)
            (self.tmp / "beacon").mkdir(exist_ok=True)
            self.assertEqual(app._detect_product(), "Agent Next Pro")
            self.assertEqual(app.product, "Agent Next Pro")
        finally:
            app.destroy()

    def test_copy_payload_and_pro_oobe_json(self):
        project = self.tmp
        payload = self._payload(
            self.tmp,
            {
                "AgentNextPro/AgentNextPro.exe": "MZ fake",
                "AgentNextPro/_internal/data.bin": "x",
            },
        )
        app = self.oobe.Oobe(self.tmp / "AgentNextPro" / "data", self.tmp)
        try:
            self.assertEqual(app._find_payload(), payload)
            app.step = app.steps - 1
            app._render()
            for _ in range(200):
                app.update()
                if app.copied:
                    break
                app.after(20, app.update)
            self.assertTrue(app.copied, "payload 应已解包")
            installed = project / "AgentNextPro"
            self.assertTrue((installed / "AgentNextPro.exe").exists())
            self.assertTrue((installed / "_internal" / "data.bin").exists())
            self.assertFalse(payload.exists(), "解包成功后 payload.zip 应被删除")
            data = installed / "data"
            oobe = self.oobe.read_json(data / "oobe.json", {})
            self.assertEqual(oobe.get("product"), "pro")
            self.assertTrue(oobe.get("pending"))
            self.assertEqual(oobe.get("language"), "zh")
            self.assertEqual(oobe.get("font_size"), 10)
            usage = self.oobe.read_json(data / "usage.json", {})
            self.assertEqual(usage.get("launches"), 1)
            self.assertFalse((self.tmp / "data").exists(), "不应写 Flash 的数据目录")
        finally:
            app.destroy()

    def test_existing_install_and_data_are_not_overwritten(self):
        project = self.tmp
        exe_dir = project / "AgentNextPro"
        exe_dir.mkdir(parents=True)
        (exe_dir / "AgentNextPro.exe").write_text("old exe", encoding="utf-8")
        data = exe_dir / "data"
        data.mkdir(parents=True)
        (data / "config.json").write_text('{"api_key": "keep"}', encoding="utf-8")
        payload = self._payload(
            self.tmp,
            {"AgentNextPro/AgentNextPro.exe": "new exe", "AgentNextPro/_internal/x.bin": "x"},
        )
        app = self.oobe.Oobe(data, self.tmp)
        try:
            app._write_settings()
            self.assertEqual((exe_dir / "AgentNextPro.exe").read_text(encoding="utf-8"), "old exe")
            self.assertFalse((data / "oobe.json").exists(), "老用户的配置不能被覆盖")
            self.assertEqual(
                self.oobe.read_json(data / "config.json", {}).get("api_key"), "keep"
            )
            usage = self.oobe.read_json(data / "usage.json", {})
            self.assertEqual(usage.get("launches"), 1)
            self.assertTrue(payload.exists(), "payload 不应被删，OOBE 还没解包")
        finally:
            app.destroy()

    def test_written_oobe_json_is_applied_by_app(self):
        # app._apply_oobe 只读取 pending、language、font_size，product 字段不影响
        sys.path.insert(0, str(ROOT))
        import app as app_module
        from pro.db import Database

        data = self.tmp / "data"
        data.mkdir()
        self.oobe.write_json(
            data / "oobe.json",
            {"pending": True, "language": "en", "font_size": 13, "product": "pro"},
        )
        db = Database(data / "x.db")
        try:
            app_module._apply_oobe(db, data)
            self.assertEqual(db.get_setting("language"), "en")
            self.assertEqual(db.get_setting("font_size"), 13)
            self.assertFalse(self.oobe.read_json(data / "oobe.json", {}).get("pending"))
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
