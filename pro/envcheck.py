"""Python / Qt 环境检测"""

from __future__ import annotations

import platform
import sys
from pathlib import Path


def report() -> str:
    lines = [
        "Agent Next Pro 环境检测",
        f"Python: {sys.version.split()[0]}",
        f"解释器: {sys.executable}",
        f"平台: {platform.platform()}",
        f"架构: {platform.architecture()[0]}",
        f"虚拟环境: {sys.prefix}",
    ]
    for module in ("PySide6", "httpx", "markdown"):
        try:
            imported = __import__(module)
            version = getattr(imported, "__version__", "已安装")
            lines.append(f"{module}: {version}")
        except Exception as exc:
            lines.append(f"{module}: 缺失（{exc}）")
    lines.append(f"项目目录: {Path(__file__).resolve().parent.parent}")
    return "\n".join(lines)
