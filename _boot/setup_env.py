from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / ".venv"
PY = VENV / "Scripts" / "python.exe"


def run(cmd: list[str]) -> int:
    print("$", " ".join(cmd), flush=True)
    process = subprocess.Popen(cmd, cwd=str(ROOT))
    return process.wait()


def main() -> int:
    if not PY.exists():
        code = run([sys.executable, "-m", "venv", str(VENV)])
        if code != 0:
            return code
    code = run([str(PY), "-m", "pip", "install", "--upgrade", "pip"])
    if code != 0:
        return code
    code = run([str(PY), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])
    if code != 0:
        return code
    print("依赖安装完成。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
