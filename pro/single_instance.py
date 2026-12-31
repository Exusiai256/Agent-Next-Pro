"""检测同一程序是否已经有实例在跑"""

from __future__ import annotations

import ctypes
import sys

WARNING = "请勿执行超过两个软件，可能导致程序冲突"


def acquire(name: str) -> bool:
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_wchar_p,
    ]
    handle = kernel32.CreateMutexW(None, 0, "Local\\" + name)
    if not handle:
        return True
    if kernel32.GetLastError() == 183:
        ctypes.windll.user32.MessageBoxW(
            0, WARNING, "Agent Next", 0x00000030
        )
        return False
    globals()["_handle"] = handle
    return True
