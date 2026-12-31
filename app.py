from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import traceback
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from pro.db import Database
from pro.single_instance import acquire
from pro.ui.main_window import MainWindow

if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
    RES_DIR = Path(getattr(sys, "_MEIPASS", ROOT))
else:
    ROOT = Path(__file__).resolve().parent
    RES_DIR = ROOT
DATA_DIR = ROOT / "data"


def _read_json(path: Path, default: dict) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default
    return value if isinstance(value, dict) else default


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _launch_oobe(base: Path, data_dir: Path) -> bool:
    candidates = [
        base / "AgentNextOOBE" / "AgentNextOOBE.exe",
        base.parent / "AgentNextOOBE" / "AgentNextOOBE.exe",
    ]
    for exe in candidates:
        if exe.exists():
            subprocess.Popen(
                [str(exe), "--data-dir", str(data_dir), "--project", str(base)],
                cwd=str(exe.parent),
            )
            return True
    script = base / "oobe" / "oobe.py"
    python = shutil.which("python") or shutil.which("py")
    if script.exists() and python:
        subprocess.Popen(
            [python, str(script), "--data-dir", str(data_dir), "--project", str(base)],
            cwd=str(base),
        )
        return True
    return False


def _first_run(base: Path, data_dir: Path) -> bool:
    usage_path = data_dir / "usage.json"
    usage = _read_json(usage_path, {"launches": 0})
    try:
        launches = int(usage.get("launches") or 0)
    except (TypeError, ValueError):
        launches = 0
    if launches >= 1:
        usage["launches"] = launches + 1
        _write_json(usage_path, usage)
        return False
    # 已有数据库的老用户，不弹 OOBE，也不动设置
    if (data_dir / "agent_next_pro.db").exists():
        usage["launches"] = 1
        _write_json(usage_path, usage)
        return False
    if _launch_oobe(base, data_dir):
        return True
    usage["launches"] = 1
    _write_json(usage_path, usage)
    return False


def _apply_oobe(db, data_dir: Path) -> None:
    oobe = _read_json(data_dir / "oobe.json", {})
    if not oobe.get("pending"):
        return
    if oobe.get("language") in ("zh", "en"):
        db.set_setting("language", oobe["language"])
    try:
        size = max(8, min(18, int(oobe.get("font_size") or 10)))
        db.set_setting("font_size", size)
    except (TypeError, ValueError):
        pass
    oobe["pending"] = False
    _write_json(data_dir / "oobe.json", oobe)


def _install_crash_log(data_dir: Path | None = None) -> None:
    log_dir = (data_dir or DATA_DIR) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    crash = log_dir / "crash.log"

    def hook(exc_type, exc, tb):
        try:
            with crash.open("a", encoding="utf-8") as handle:
                handle.write("".join(traceback.format_exception(exc_type, exc, tb)))
                handle.write("\n---\n")
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook
    threading.excepthook = lambda args: hook(
        args.exc_type, args.exc_value, args.exc_traceback
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Agent Next Pro")
    parser.add_argument("--db", default=str(DATA_DIR / "agent_next_pro.db"))
    parser.add_argument("--reset-window", action="store_true", help="忽略保存的窗口状态")
    parser.add_argument("--console", action="store_true", help="启动时打开 Pro 控制台")
    args = parser.parse_args()

    db_path = Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    data_dir = db_path.parent
    if not acquire("AgentNextPro"):
        return 1
    _install_crash_log(data_dir)

    if _first_run(ROOT, data_dir):
        return 1

    db = Database(db_path)
    app = QApplication(sys.argv)
    app.setApplicationName("Agent Next Pro")
    app.setOrganizationName("Agent Next")

    _apply_oobe(db, data_dir)

    from pro.i18n import set_language

    set_language(str(db.get_setting("language", "zh")))
    window = MainWindow(db, db_path.parent, console=args.console)
    icon_path = RES_DIR / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
