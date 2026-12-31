"""DPAPI 小工具，和 Flash 版同一套 Windows 能力，但 Pro 有自己的存储层"""

from __future__ import annotations

import base64
import ctypes
import sys

PREFIX = "dpapi:"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.c_void_p)]


def _blob(payload: bytes):
    buffer = ctypes.create_string_buffer(payload, len(payload))
    return _Blob(len(payload), ctypes.cast(buffer, ctypes.c_void_p)), buffer


def protect(text: str) -> str:
    value = str(text or "")
    if not value or value.startswith(PREFIX) or sys.platform != "win32":
        return value
    try:
        source, _buffer = _blob(value.encode("utf-8"))
        target = _Blob()
        ok = ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)
        )
        if not ok:
            return value
        try:
            data = ctypes.string_at(target.pbData, target.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.pbData))
        return PREFIX + base64.b64encode(data).decode("ascii")
    except Exception:
        return value


def unprotect(text: str) -> str:
    value = str(text or "")
    if not value.startswith(PREFIX):
        return value
    if sys.platform != "win32":
        return ""
    try:
        data = base64.b64decode(value[len(PREFIX) :])
        source, _buffer = _blob(data)
        target = _Blob()
        ok = ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)
        )
        if not ok:
            return ""
        try:
            raw = ctypes.string_at(target.pbData, target.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.pbData))
        return raw.decode("utf-8", "replace")
    except Exception:
        return ""
