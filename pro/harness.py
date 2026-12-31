"""HARNESS：Pro 版的工具调用循环

名字借的是 DeepSeek Harness 的用法——让模型不只会说话，还能在这台电脑上
真的敲命令、看文件、写文件。只在 Pro 里有；Flash 和 Micro 不掺和。

设计上的几条土规矩：
- 模型每要动一次手，默认都要先问过坐在电脑前的人（approver）；
- 涉及管理员权限的操作，普通权限下不去硬闯，直接返回一句固定的话；
- 工具输出有上限，免得一条 dir /s 把上下文撑爆；
- 每一轮工具调用都落库（assistant tool_calls + tool 结果），下一轮还能接着聊。
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from . import api

ADMIN_MESSAGE = "该功能需要管理员权限，请使用管理员权限打开.bat文件"
ADMIN_BAT_NAME = "run-pro-admin.bat"

# 访问权限：
#   ACCESS_WORKSPACE（默认）—— 可以读整台电脑，但只能在 HARNESS 工作区里写入；
#   ACCESS_READONLY —— 只能读整台电脑，什么都不能写、也不能运行命令；
#   ACCESS_FULL —— 全部访问权限（读写任意位置，需要二次确认）。
ACCESS_READONLY = "readonly"
ACCESS_WORKSPACE = "workspace"
ACCESS_FULL = "full"
ACCESS_MODES: list[str] = [ACCESS_WORKSPACE, ACCESS_READONLY, ACCESS_FULL]
ACCESS_LABELS: dict[str, str] = {
    ACCESS_WORKSPACE: "可读全盘 · 只写工作区",
    ACCESS_READONLY: "只读全盘",
    ACCESS_FULL: "全部访问权限",
}
ACCESS_HINTS: dict[str, str] = {
    ACCESS_WORKSPACE: "可以读取、列出这台电脑上的任意目录，也可以运行只读命令；但写文件、改文件只能在 HARNESS 工作区里，命令里明显的写入操作也只能落在工作区内。",
    ACCESS_READONLY: "可以读取、列出这台电脑上的任意文件；不能写文件，也不能运行命令。",
    ACCESS_FULL: "模型可以读写这台电脑上的任意位置、运行任意命令（受保护的系统目录仍需要管理员权限）。开启前需要二次确认。",
}
DEFAULT_WORKSPACE_NAME = "workspace"

MAX_TOOL_OUTPUT = 24000
TRUNCATE_HEAD = 15000
TRUNCATE_TAIL = 7500
MAX_READ_LINES = 2000
DEFAULT_READ_LINES = 400
DEFAULT_SHELL_TIMEOUT = 60
MAX_SHELL_TIMEOUT = 600
MAX_LIST_ENTRIES = 300


# ---------------------------------------------------------------------------
# 权限
# ---------------------------------------------------------------------------


def is_admin() -> bool:
    """当前进程是不是已经拿到管理员权限。"""
    try:
        if sys.platform == "win32":
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return os.geteuid() == 0
    except Exception:
        return False


def admin_status_text(admin: bool | None = None) -> str:
    elevated = is_admin() if admin is None else bool(admin)
    if elevated:
        return "当前已是管理员权限"
    return "当前是普通权限（需要管理员权限的操作会提示用管理员身份打开 " + ADMIN_BAT_NAME + "）"


def default_workspace() -> Path:
    """默认工作区：程序目录下的 workspace 文件夹（exe 版就在 exe 旁边）。"""
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
    else:
        root = Path(__file__).resolve().parent.parent
    return root / DEFAULT_WORKSPACE_NAME


def normalize_access_mode(mode: Any) -> str:
    text = str(mode or "").strip().lower()
    return text if text in ACCESS_MODES else ACCESS_WORKSPACE


def access_mode_label(mode: Any) -> str:
    return ACCESS_LABELS[normalize_access_mode(mode)]


def access_mode_hint(mode: Any) -> str:
    return ACCESS_HINTS[normalize_access_mode(mode)]


def _path_key(path: Path) -> str:
    try:
        text = str(path.resolve())
    except OSError:
        text = str(path)
    return text.replace("/", "\\").rstrip("\\").lower()


def _protected_roots() -> list[str]:
    roots: list[str] = []
    if sys.platform != "win32":
        return roots
    for env_name in ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        value = os.environ.get(env_name)
        if value and value not in roots:
            roots.append(value)
    for fallback in (r"C:\Windows", r"C:\Program Files", r"C:\Program Files (x86)"):
        if fallback.lower() not in [item.lower() for item in roots]:
            roots.append(fallback)
    return roots


def protected_path_reason(path: Path) -> str | None:
    """写入系统目录 / Program Files 这类地方需要管理员权限。"""
    key = _path_key(path)
    for root in _protected_roots():
        prefix = _path_key(Path(root))
        if not prefix:
            continue
        if key == prefix or key.startswith(prefix + "\\"):
            return f"目标在受保护目录 {root} 下"
    return None


# 一看就知道要管理员权限的命令。宁可多提示一句，也别让命令半路失败还说不清原因。
_ADMIN_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bnet\s+user\s+\S+\s+\S+", re.I), "修改账户信息"),
    (re.compile(r"\bnet\s+user\b[^\r\n]*(/add|/delete|/active\s*:)", re.I), "增删账户或启用账户"),
    (re.compile(r"\bnet\s+localgroup\b[^\r\n]*(/add|/delete)\b", re.I), "修改本地用户组"),
    (re.compile(r"\bnet\s+(start|stop|pause|continue)\s+\S+", re.I), "启停系统服务"),
    (re.compile(r"\bnet\s+share\b[^\r\n]*=", re.I), "创建或修改共享"),
    (re.compile(r"\bsc(?:\.exe)?\s+(create|delete|config|start|stop|pause|continue|failure|sdset|privs|sidtype)\b", re.I), "配置或启停系统服务"),
    (re.compile(r"\b(New-Service|Set-Service|Start-Service|Stop-Service|Restart-Service|Suspend-Service|Resume-Service|Remove-Service|Set-ServiceAcl)\b", re.I), "管理系统服务"),
    (re.compile(r"\b(New-LocalUser|Remove-LocalUser|Set-LocalUser|Rename-LocalUser|Enable-LocalUser|Disable-LocalUser|New-LocalGroup|Remove-LocalGroup|Rename-LocalGroup|Add-LocalGroupMember|Remove-LocalGroupMember)\b", re.I), "管理本机账户"),
    (re.compile(r"\b(reg(?:\.exe)?\s+(add|delete|import|restore|load|unload))\b", re.I), "修改注册表"),
    (re.compile(r"\b(HKLM:|HKEY_LOCAL_MACHINE|HKCR:|HKEY_CLASSES_ROOT)\b", re.I), "修改系统注册表"),
    (re.compile(r"\b(bcdedit|bcdboot|diskpart|chkdsk|sfc(?:\.exe)?|dism(?:\.exe)?|pnputil|takeown|vssadmin|fsutil|mountvol|bootrec|reagentc|auditpol|secedit|iisreset)\b", re.I), "系统级维护命令"),
    (re.compile(r"\bformat(?:-volume)?\s+[a-z]:", re.I), "格式化磁盘"),
    (re.compile(r"\b(Initialize-Disk|Clear-Disk|New-Partition|Resize-Partition|Remove-Partition|Format-Volume|Optimize-Volume|Repair-Volume)\b", re.I), "磁盘分区操作"),
    (re.compile(r"\bwsl(?:\.exe)?\b[^\r\n]*--(install|unregister|update|shutdown|terminate)\b", re.I), "管理 WSL"),
    (re.compile(r"\bnetsh\s+(advfirewall|winsock|int(?:erface)?\s+(ip|ipv4|ipv6)\s+(set|reset|add|delete))", re.I), "系统网络配置"),
    (re.compile(r"\b(New-NetFirewallRule|Set-NetFirewallRule|Remove-NetFirewallRule|Enable-NetFirewallRule|Disable-NetFirewallRule|New-NetIPAddress|Remove-NetIPAddress|Set-NetIPInterface|Set-DnsClientServerAddress|New-NetRoute|Remove-NetRoute)\b", re.I), "系统网络配置"),
    (re.compile(r"\b(schtasks(?:\.exe)?\s+/(create|delete|change|run)|Register-ScheduledTask|Unregister-ScheduledTask|Set-ScheduledTask|Disable-ScheduledTask|Enable-ScheduledTask)\b", re.I), "管理系统计划任务"),
    (re.compile(r"\b(Enable-WindowsOptionalFeature|Disable-WindowsOptionalFeature|Add-WindowsCapability|Remove-WindowsCapability)\b", re.I), "修改 Windows 可选功能"),
    (re.compile(r"\b(Set-TimeZone|Set-Date|Setx(?:\.exe)?\s+[^\r\n]*/M\b)\b", re.I), "修改系统时间或环境变量"),
    (re.compile(r"\b(shutdown(?:\.exe)?\s+/[sr]|Restart-Computer|Stop-Computer)\b", re.I), "关机或重启电脑"),
    (re.compile(r"\b(choco\s+install|msiexec(?:\.exe)?\s+/i)\b", re.I), "安装系统级软件"),
    (re.compile(r"\bSet-ExecutionPolicy\b(?![^\r\n]*-Scope\s+CurrentUser)", re.I), "修改系统执行策略"),
    (re.compile(r"\b(?:Copy-Item|Move-Item|Remove-Item|Rename-Item|New-Item|Set-Content|Add-Content|Out-File|mkdir|md|copy|move|del|erase|rmdir|rd)\b[^\r\n]*(?:[a-z]:\\(?:windows|program files|program files \(x86\))\b|%windir%|%systemroot%|%programfiles%|\$env:(?:windir|systemroot|programfiles))", re.I), "写入受保护目录"),
    (re.compile(r"(?:>|>>)\s*(?:[a-z]:\\(?:windows|program files|program files \(x86\))\b|\$env:(?:windir|systemroot|programfiles))", re.I), "写入受保护目录"),
]

_ADMIN_OUTPUT_PATTERN = re.compile(
    r"access is denied|拒绝访问|access to the path .{0,200} is denied|对路径.{0,200}的访问被拒绝|"
    r"requires elevation|需要提升|请求的操作需要提升|elevation required|"
    r"must be run as administrator|requires administrator|administrator privileges|"
    r"以管理员身份运行|没有足够权限|权限不足|unauthorizedaccessexception|"
    r"attempted to perform an unauthorized operation|0x80070005",
    re.I,
)

# 命令里出现这些形式的路径就当作“工作区外”的候选
# 盘符路径（前面不能紧跟字母，免得把 https:// 里的 s:/ 当成盘符）
_SHELL_ABS_PATH = re.compile(r"(?<![A-Za-z])[A-Za-z]:(?:[\\/][^\s\"'|;<>)]*|(?![\\/])[^\s\"'|;<>)]+)")
_SHELL_UNC_PATH = re.compile(r"\\\\[A-Za-z0-9_.$-]+\\[^\s\"'|;<>)]*")
_SHELL_HOME_PATH = re.compile(r"(?:^|[\s\"'(=])~[\\/][^\s\"'|;<>)]*")
_SHELL_ENV_PATH = re.compile(
    r"(?:\$env:(?:USERPROFILE|HOMEPATH|HOMEDRIVE|APPDATA|LOCALAPPDATA|TEMP|TMP|SystemDrive|SystemRoot|windir|ProgramFiles|ProgramFiles\(x86\)|ProgramData|PUBLIC)|%(?:USERPROFILE|HOMEPATH|HOMEDRIVE|APPDATA|LOCALAPPDATA|TEMP|TMP|SystemDrive|SystemRoot|windir|ProgramFiles|ProgramFiles\(x86\)|ProgramData|PUBLIC)%)",
    re.I,
)
_SHELL_PARENT_PATH = re.compile(r"(?:^|[\s\"'(=])\.\.(?:[\\/]|(?=$|[\s\"');&|]))")
_SHELL_TILDE_PATH = re.compile(r"(?:^|[\s\"'(=])(~[\\/][^\s\"'|;<>)]*)")

# “可读全盘 · 只写工作区”模式下，命令里一旦出现这些写入动作，就要求涉及的路径都在工作区内。
# 这是按命令文本做的静态预检，宁可多拦：拿不准的写入一律请用户切到「全部访问权限」。
_SHELL_WRITE_ACTION = re.compile(
    r"(?i)(?:^|[|;&\r\n{(]|\s)(?:"
    r"set-content|add-content|out-file|new-item|remove-item|rename-item|move-item|copy-item|"
    r"clear-content|set-itemproperty|new-itemproperty|remove-itemproperty|"
    r"mkdir|md|copy|move|del|erase|rmdir|rd|ren|ni|ri|mi|cp|mv|export-csv|export-clixml|"
    r"invoke-webrequest|start-bitstransfer|expand-archive|compress-archive|tar|"
    r"set-acl|takeown|icacls|attrib|robocopy|xcopy|format|diskpart|reg(?:\.exe)?\s+(?:add|delete|import|copy)|"
    r"schtasks|sc(?:\.exe)?\s+(?:create|delete|config)|"
    r"wsl|pip\s+install|npm\s+install|pnpm\s+add|winget|choco|scoop|"
    r"python|py|node|powershell|pwsh|cmd|bash|sh"
    r")(?=$|[\s\"'./\\])"
    r"|\.(?:writealltext|writeallbytes|writealllines|appendalltext|appendalllines|create|createtext|delete|move|copy)\s*\("
    r"|\b(?:echo|printf|write-output|write-host|tee-object|set|export)\b[^\r\n;|&]*?(?:>>?|(?<![<>])>[^\s])"
    r"|(?:^|[^0-9<]|[123])>>?(?!&)\s*(?=[^\s&>0-9])"
    r"|(?:\|\s*(?:tee|tee-object|out-file|set-content|add-content))"
)


def _shell_outside_paths(command: str, cwd: Path, base: Path) -> list[str]:
    """命令文本里明显指向工作区外（相对 cwd 解析后）的路径片段。"""
    outside: list[str] = []
    seen: set[str] = set()

    def check(token: str) -> None:
        token = token.strip().strip("\"'")
        if not token or token in seen:
            return
        seen.add(token)
        try:
            resolved = _resolve_path(token, cwd)
        except Exception:
            resolved = cwd
        if not _within(resolved, base):
            outside.append(token)

    for regex in (_SHELL_ABS_PATH, _SHELL_UNC_PATH, _SHELL_TILDE_PATH, _SHELL_ENV_PATH):
        for match in regex.finditer(command):
            text = match.group(0)
            if regex is _SHELL_ENV_PATH:
                # $env:XXX / %XXX% 这类路径：能展开就按展开后的位置判断，展不开的一律当外部
                raw = text
                name = ""
                if raw.lower().startswith("$env:"):
                    name = raw[5:]
                elif raw.startswith("%") and raw.endswith("%"):
                    name = raw[1:-1]
                expanded = os.environ.get(name) or os.environ.get(name.upper()) or ""
                if not expanded:
                    if raw not in seen:
                        seen.add(raw)
                        outside.append(text)
                    continue
                check(expanded)
                continue
            cleaned = text.lstrip(" \t\r\n\"'(=")
            check(cleaned.split(")")[0] if regex is _SHELL_TILDE_PATH else cleaned)
    for match in _SHELL_PARENT_PATH.finditer(command):
        text = match.group(0)
        token = text.lstrip(" \t\r\n\"'(=")
        start = command.find("..", match.start())
        tail = command[start:] if start >= 0 else token
        check(tail.split()[0] if tail.split() else token)
    return outside


def _shell_writes(command: str) -> bool:
    return bool(_SHELL_WRITE_ACTION.search(str(command or "")))


def _within(path: Path, root: Path) -> bool:
    key = _path_key(path)
    prefix = _path_key(root)
    return key == prefix or key.startswith(prefix + "\\")


def _workspace_denied(message: str) -> dict[str, Any]:
    return _denied(message, blocked=True)


def workspace_violation(
    name: str,
    args: dict[str, Any],
    workspace: Path | str | None,
    mode: Any = ACCESS_WORKSPACE,
) -> str | None:
    """按访问权限预检一次工具调用；返回拒绝原因，None 表示放行。

    - 全部访问权限：不在这里拦（受保护目录/管理员操作仍走 admin 预检）。
    - 只读全盘：read_file / list_dir 可以读任意位置；write_file、run_shell 一律拦下。
    - 可读全盘 · 只写工作区（默认）：read_file / list_dir 可以读任意位置；
      写文件只能写在工作区里；run_shell 里出现写入动作时，工作目录和命令里提到的
      路径都必须落在工作区内（只读命令可以读任意位置）。
    """
    access = normalize_access_mode(mode)
    if access == ACCESS_FULL:
        return None
    base = _normalize_workspace(workspace)
    scope = ACCESS_LABELS[ACCESS_READONLY] if access == ACCESS_READONLY else ACCESS_LABELS[ACCESS_WORKSPACE]
    if access == ACCESS_READONLY and name in ("run_shell", "write_file"):
        action = "运行命令" if name == "run_shell" else "写文件"
        return (
            f"未执行：当前 HARNESS 访问权限为「{ACCESS_LABELS[ACCESS_READONLY]}」，不允许{action}。"
            f"只读模式可以读取任意文件，但不能写；要{action}，请在对话页底部把权限切到"
            "「可读全盘 · 只写工作区」或「全部访问权限」（需要二次确认）后再试。"
        )
    if name in ("read_file", "list_dir"):
        return None
    if name == "write_file":
        path = _resolve_path(args.get("path"), base)
        if not _within(path, base):
            return (
                f"未执行：当前权限为「{scope}」，写操作只能落在工作区 {base} 内；"
                f"{path} 在工作区外。要写工作区外的位置，请在对话页底部切换为「全部访问权限」（需要二次确认）。"
            )
        return None
    if name == "run_shell":
        command = str(args.get("command") or "")
        cwd_raw = args.get("cwd")
        cwd = _resolve_path(cwd_raw, base) if cwd_raw else base
        if not _shell_writes(command):
            return None
        if not _within(cwd, base):
            return (
                f"未执行：当前权限为「{scope}」，含写入动作的命令只能在工作区 {base} 内运行；"
                f"工作目录 {cwd} 在工作区外。只读命令（不写任何东西）可以在任意目录运行。"
            )
        outside = _shell_outside_paths(command, cwd, base)
        if outside:
            return (
                f"未执行：当前权限为「{scope}」，含写入动作的命令只能操作工作区 {base} 里的路径；"
                f"命令里提到了工作区外的位置（{outside[0]}）。"
                "只想读取的话请改用 read_file / list_dir，或去掉写入动作；要写工作区外，请切换为「全部访问权限」（需要二次确认）。"
            )
        return None
    return None


def admin_shell_reason(command: str) -> str | None:
    text = str(command or "")
    if sys.platform != "win32":
        return None
    for pattern, reason in _ADMIN_RULES:
        if pattern.search(text):
            return reason
    return None


def looks_like_admin_error(text: str) -> bool:
    return bool(_ADMIN_OUTPUT_PATTERN.search(str(text or "")))


def precheck_admin(name: str, args: dict[str, Any], workspace: Path | str | None = None) -> str | None:
    """在让用户点「允许」之前先看一眼：这活儿是不是压根就得管理员来干。"""
    if name == "run_shell":
        return admin_shell_reason(str(args.get("command") or ""))
    if name == "write_file":
        path = _resolve_path(args.get("path"), workspace)
        return protected_path_reason(path)
    return None


# ---------------------------------------------------------------------------
# 工具定义
# ---------------------------------------------------------------------------


TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": (
                "在这台 Windows 电脑上用 PowerShell 执行一条命令，返回退出码和输出。"
                "命令在 HARNESS 工作目录下运行，不会弹出交互窗口；"
                "需要管理员权限的命令在普通权限下不会被执行，而是返回权限提示。"
                "适合列目录、搜索、运行脚本、构建、查看进程等。破坏性操作先用别的工具确认清楚。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的 PowerShell 命令，不要写交互式命令"},
                    "cwd": {"type": "string", "description": "可选的工作目录，默认用 HARNESS 工作目录；可写相对路径或绝对路径"},
                    "timeout": {"type": "integer", "description": "超时秒数，1 到 600，默认 60"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "按文本读取一个文件，返回带行号的内容。大文件用 offset/limit 分段读。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件路径，可相对 HARNESS 工作目录或绝对路径"},
                    "offset": {"type": "integer", "description": "从第几行开始读（从 1 开始），默认 1"},
                    "limit": {"type": "integer", "description": "最多读多少行，默认 400，最大 2000"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "把文本写入文件（默认覆盖，mode=append 追加）。父目录不存在会自动创建；写入系统目录需要管理员权限。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件路径，可相对 HARNESS 工作目录或绝对路径"},
                    "content": {"type": "string", "description": "要写入的完整文本内容"},
                    "mode": {"type": "string", "enum": ["overwrite", "append"], "description": "overwrite 覆盖（默认）或 append 追加"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "列出目录里的文件和子目录，标出类型和大小；默认列 HARNESS 工作目录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "目录路径，默认 HARNESS 工作目录"},
                },
            },
        },
    },
]


def tool_names() -> list[str]:
    return [item["function"]["name"] for item in TOOLS]


def build_system_hint(workspace: Path | str, access_mode: Any = ACCESS_WORKSPACE) -> str:
    """临时追加在系统提示词后面的一段话，不写回用户自己的提示词。"""
    access = normalize_access_mode(access_mode)
    if access == ACCESS_READONLY:
        rule = (
            f"- 当前权限：{ACCESS_LABELS[ACCESS_READONLY]}。可以读取、列出这台电脑上的任意文件（read_file / list_dir）；"
            "不能写文件，也不能运行命令；"
            "不要尝试绕过，遇到拒绝就如实告诉用户。\n"
        )
    elif access == ACCESS_FULL:
        rule = (
            "- 当前权限：全部访问权限（用户已二次确认）。可以访问这台电脑上的其他位置，"
            "但受保护的系统目录和需要管理员的命令仍会被拦住，不要尝试绕过。\n"
        )
    else:
        rule = (
            f"- 当前权限：{ACCESS_LABELS[ACCESS_WORKSPACE]}。可以读取、列出这台电脑上的任意目录，也可以用 run_shell 运行"
            f"只读命令（如查看目录、读取内容、查询信息）；但写文件只能用 write_file 写在工作区 {workspace} 内，"
            "含写入动作的命令也只能在工作区内运行、只能操作工作区里的路径。"
            "要写工作区外的位置，先告诉用户需要切到「全部访问权限」（需要二次确认），不要尝试绕过。\n"
        )
    return (
        "\n\n## HARNESS 模式\n"
        "你现在运行在 Agent Next Pro 的 HARNESS 模式里，可以直接调用工具在这台 Windows 电脑上完成任务：\n"
        "- run_shell：用 PowerShell 执行命令；read_file / write_file / list_dir：读写文件、列目录。\n"
        f"- HARNESS 工作目录：{workspace}。相对路径都相对它解析。\n"
        + rule
        +
        "- 先查清楚再动手，不要编造命令输出或文件内容；多步任务一步一步调用工具，直到真正完成再给最终答复。\n"
        "- 删除、覆盖、结束进程、改系统设置这类破坏性操作，先向用户说明清楚再调用工具。\n"
        "- 如果工具结果或提示里说需要管理员权限，请把下面这句话原样告诉用户，不要自己尝试绕过权限："
        + ADMIN_MESSAGE
        + "\n"
    )


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def _truncate(text: str, limit: int = MAX_TOOL_OUTPUT) -> str:
    text = str(text or "")
    if len(text) <= limit:
        return text
    omitted = len(text) - TRUNCATE_HEAD - TRUNCATE_TAIL
    return (
        text[:TRUNCATE_HEAD]
        + f"\n…（输出过长，已省略中间 {omitted} 个字符）…\n"
        + text[-TRUNCATE_TAIL:]
    )


def _resolve_path(raw: Any, workspace: Path | str | None) -> Path:
    value = str(raw or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1]
    base = Path(workspace).expanduser() if workspace else default_workspace()
    if not value:
        return base.resolve()
    value = os.path.expandvars(os.path.expanduser(value))
    path = Path(value)
    if not path.is_absolute():
        path = base / path
    try:
        return path.resolve()
    except OSError:
        return path


def _decode_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        if encoding == "utf-16" and not raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            continue
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", "replace")


def _ok(content: str) -> dict[str, Any]:
    return {"content": content, "ok": True, "admin_required": False, "blocked": False}


def _fail(content: str) -> dict[str, Any]:
    return {"content": content, "ok": False, "admin_required": False, "blocked": False}


def _denied(content: str, blocked: bool = False) -> dict[str, Any]:
    return {"content": content, "ok": False, "admin_required": False, "blocked": blocked}


def _admin_required(detail: str = "") -> dict[str, Any]:
    content = ADMIN_MESSAGE
    if detail:
        content += "\n" + detail
    return {"content": content, "ok": False, "admin_required": True, "blocked": False}


def _permission_denied(action: str, exc: Exception, admin_fn: Callable[[], bool]) -> dict[str, Any]:
    if not admin_fn():
        return _admin_required(f"未完成：{action}（{type(exc).__name__}: {exc}）")
    return _fail(f"操作失败：{action}（{type(exc).__name__}: {exc}）")


def parse_arguments(raw: Any) -> tuple[dict[str, Any], str | None]:
    """把模型给的 arguments 解析成 dict；解析不了就返回一句能看懂的报错。"""
    if isinstance(raw, dict):
        return raw, None
    text = str(raw or "").strip()
    if not text:
        return {}, None
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        return {}, f"工具参数不是合法的 JSON：{exc}。请检查参数格式后重试。"
    if not isinstance(value, dict):
        return {}, "工具参数必须是一个 JSON 对象（{...}）。"
    return value, None


# ---------------------------------------------------------------------------
# 工具执行
# ---------------------------------------------------------------------------


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _run_shell(
    command: str,
    workspace: Path,
    args: dict[str, Any],
    stop_event: threading.Event | None,
    admin_fn: Callable[[], bool],
) -> dict[str, Any]:
    if not str(command or "").strip():
        return _fail("run_shell 缺少 command 参数。")
    cwd_raw = args.get("cwd")
    cwd = _resolve_path(cwd_raw, workspace) if cwd_raw else workspace
    if not cwd.is_dir():
        return _fail(f"工作目录不存在或不是目录：{cwd}")
    try:
        timeout = int(args.get("timeout") or DEFAULT_SHELL_TIMEOUT)
    except (TypeError, ValueError):
        timeout = DEFAULT_SHELL_TIMEOUT
    timeout = max(1, min(MAX_SHELL_TIMEOUT, timeout))
    if sys.platform == "win32":
        prefix = (
            "$ProgressPreference='SilentlyContinue'; "
            "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
            "$OutputEncoding=[System.Text.Encoding]::UTF8; "
        )
        script = prefix + str(command)
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        argv = [
            "powershell.exe",
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded,
        ]
    else:
        argv = ["/bin/sh", "-lc", str(command)]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )
    except OSError as exc:
        return _fail(f"没能启动 PowerShell：{exc}")

    started = time.monotonic()
    timed_out = False
    stopped = False
    out = b""
    err = b""
    try:
        while True:
            if stop_event is not None and stop_event.is_set():
                stopped = True
                _kill_tree(proc)
                break
            try:
                out, err = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() - started >= timeout:
                    timed_out = True
                    _kill_tree(proc)
                    break
        if timed_out or stopped:
            try:
                out, err = proc.communicate(timeout=4)
            except Exception:
                pass
    finally:
        if proc.poll() is None:
            _kill_tree(proc)
            try:
                proc.communicate(timeout=2)
            except Exception:
                pass

    code = proc.returncode if proc.returncode is not None else -1
    stdout = _decode_bytes(out or b"").replace("\r\n", "\n").replace("\r", "\n")
    stderr = _decode_bytes(err or b"").replace("\r\n", "\n").replace("\r", "\n")
    parts: list[str] = []
    if stdout.strip():
        parts.append(stdout.rstrip("\n"))
    if stderr.strip():
        parts.append("[stderr]\n" + stderr.rstrip("\n"))
    body = "\n".join(parts).strip("\n") or "（无输出）"
    body = _truncate(body)

    if stopped:
        return _denied(f"用户已停止，命令被终止。\n退出码：{code}\n--- 输出 ---\n{body}", blocked=True)
    if timed_out:
        return _fail(f"命令超过 {timeout} 秒还没结束，已被终止。可以调大 timeout（最大 {MAX_SHELL_TIMEOUT} 秒）或换更快的命令。\n退出码：{code}\n--- 输出 ---\n{body}")
    raw_text = stdout + "\n" + stderr
    if code != 0 and not admin_fn() and looks_like_admin_error(raw_text):
        return _admin_required(
            f"命令没有执行成功（退出码 {code}），输出看起来是权限不够。\n--- 输出 ---\n{body}"
        )
    header = f"退出码：{code}\n工作目录：{cwd}\n--- 输出 ---\n{body}"
    result = _ok(header) if code == 0 else _fail(header)
    return result


def _read_file(path: Path, args: dict[str, Any], admin_fn: Callable[[], bool]) -> dict[str, Any]:
    if not path.exists():
        return _fail(f"文件不存在：{path}")
    if path.is_dir():
        return _fail(f"这是一个目录，不是文件：{path}。列目录请用 list_dir。")
    try:
        size = path.stat().st_size
        if size > 12_000_000:
            return _fail(f"文件太大（{size} 字节），read_file 只适合读文本文件；可以改用 run_shell 配合 Select-String 搜索片段。")
        raw = path.read_bytes()
    except PermissionError as exc:
        return _permission_denied(f"读取 {path}", exc, admin_fn)
    except OSError as exc:
        return _fail(f"读取失败：{path}（{exc}）")
    if b"\x00" in raw[:4096] and not raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return _fail(f"{path} 看起来是二进制文件（{size} 字节），不能按文本读取。")
    try:
        text = _decode_bytes(raw)
    except Exception as exc:
        return _fail(f"解码失败：{exc}")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    try:
        offset = max(1, int(args.get("offset") or 1))
    except (TypeError, ValueError):
        offset = 1
    try:
        limit = int(args.get("limit") or DEFAULT_READ_LINES)
    except (TypeError, ValueError):
        limit = DEFAULT_READ_LINES
    limit = max(1, min(MAX_READ_LINES, limit))
    selected = lines[offset - 1 : offset - 1 + limit]
    if not selected:
        return _ok(f"{path}（共 {len(lines)} 行，offset={offset} 已超出文件末尾）")
    numbered = "\n".join(f"{offset + index:>5} | {line}" for index, line in enumerate(selected))
    last = offset + len(selected) - 1
    content = f"{path}（共 {len(lines)} 行，显示第 {offset}-{last} 行）\n{numbered}"
    return _ok(_truncate(content))


def _write_file(path: Path, args: dict[str, Any], admin_fn: Callable[[], bool]) -> dict[str, Any]:
    if path.exists() and path.is_dir():
        return _fail(f"目标是一个目录，不能写入：{path}")
    content = args.get("content")
    if content is None:
        return _fail("write_file 缺少 content 参数。")
    content = str(content)
    mode = str(args.get("mode") or "overwrite").lower()
    if mode not in ("overwrite", "append"):
        mode = "overwrite"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if mode == "append":
            with open(path, "a", encoding="utf-8", newline="") as handle:
                handle.write(content)
        else:
            path.write_text(content, encoding="utf-8", newline="")
    except PermissionError as exc:
        return _permission_denied(f"写入 {path}", exc, admin_fn)
    except OSError as exc:
        return _fail(f"写入失败：{path}（{type(exc).__name__}: {exc}）")
    size = len(content.encode("utf-8"))
    action = "追加" if mode == "append" else "覆盖写入"
    return _ok(f"已{action} {path}（{size} 字节）")


def _list_dir(path: Path, admin_fn: Callable[[], bool]) -> dict[str, Any]:
    if not path.exists():
        return _fail(f"目录不存在：{path}")
    if not path.is_dir():
        return _fail(f"这不是目录：{path}。读文件请用 read_file。")
    try:
        entries = list(os.scandir(path))
    except PermissionError as exc:
        return _permission_denied(f"列出 {path}", exc, admin_fn)
    except OSError as exc:
        return _fail(f"列出目录失败：{path}（{exc}）")
    entries.sort(key=lambda item: (not item.is_dir(), item.name.lower()))
    total = len(entries)
    shown = entries[:MAX_LIST_ENTRIES]
    lines: list[str] = []
    for entry in shown:
        try:
            is_dir = entry.is_dir()
        except OSError:
            is_dir = False
        if is_dir:
            lines.append(f"[DIR ] {entry.name}")
        else:
            try:
                size = entry.stat().st_size
                lines.append(f"[FILE] {entry.name}  ({size} 字节)")
            except OSError:
                lines.append(f"[FILE] {entry.name}")
    if total > len(shown):
        lines.append(f"…还有 {total - len(shown)} 项未列出（共 {total} 项），可以指定更具体的子目录。")
    header = f"{path}（共 {total} 项）"
    body = "\n".join(lines) if lines else "（空目录）"
    return _ok(_truncate(header + "\n" + body))


def execute_tool(
    name: str,
    arguments: Any,
    workspace: Path | str | None = None,
    *,
    stop_event: threading.Event | None = None,
    admin_fn: Callable[[], bool] = is_admin,
    access_mode: Any = ACCESS_WORKSPACE,
) -> dict[str, Any]:
    """执行一次工具调用，永远返回 dict，不往外抛异常（异常也要让模型看得见）。"""
    base = Path(workspace).expanduser() if workspace else default_workspace()
    try:
        base = base.resolve()
    except OSError:
        pass
    args, error = parse_arguments(arguments)
    if error:
        return _fail(error)
    violation = workspace_violation(name, args, base, access_mode)
    if violation:
        return _workspace_denied(violation)
    try:
        if name == "run_shell":
            return _run_shell(str(args.get("command") or ""), base, args, stop_event, admin_fn)
        if name == "read_file":
            return _read_file(_resolve_path(args.get("path"), base), args, admin_fn)
        if name == "write_file":
            return _write_file(_resolve_path(args.get("path"), base), args, admin_fn)
        if name == "list_dir":
            return _list_dir(_resolve_path(args.get("path"), base), admin_fn)
        return _fail(f"未知工具：{name}。可用工具：{'、'.join(tool_names())}")
    except Exception as exc:  # 工具内部出岔子，也要变成模型能读到的结果
        return _fail(f"工具执行出错（{type(exc).__name__}）：{exc}")


# ---------------------------------------------------------------------------
# Agent 循环
# ---------------------------------------------------------------------------


def _normalize_workspace(workspace: str | Path | None) -> Path:
    path = Path(workspace).expanduser() if workspace else default_workspace()
    try:
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
        path = path.resolve()
    except OSError:
        try:
            path = path.resolve()
        except OSError:
            path = default_workspace()
    return path


def run_agent(
    profile: dict[str, Any],
    messages: list[dict[str, Any]],
    *,
    stop_event: threading.Event | None = None,
    logger: api.Logger | None = None,
    prompt: str | None = None,
    retry: dict[str, Any] | None = None,
    workspace: str | Path | None = None,
    max_rounds: int = 12,
    approver: Callable[[str, dict[str, Any]], bool] | None = None,
    admin_fn: Callable[[], bool] = is_admin,
    tools: list[dict[str, Any]] | None = None,
    access_mode: Any = ACCESS_WORKSPACE,
) -> Iterator[dict[str, Any]]:
    """HARNESS 主循环：请求模型 → 有 tool_calls 就逐个执行并回填 → 再请求，直到模型给最终答复。

    产出的事件（供界面消费）：
      content / reasoning / usage / retry —— 原样来自 api.stream_chat
      assistant   —— 本轮模型消息（content/reasoning/tool_calls/usage），界面负责落库
      tool_start  —— 准备执行某个工具
      tool_result —— 某个工具的结果（界面落库为 role=tool 的消息）
      admin_required —— 某个操作需要管理员权限（message 即固定提示语）
      done        —— 整个 HARNESS 回合结束
    """
    work_dir = _normalize_workspace(workspace)
    access = normalize_access_mode(access_mode)
    max_rounds = max(1, int(max_rounds or 12))
    base_prompt = str(prompt if prompt is not None else profile.get("system_prompt") or "")
    harness_prompt = base_prompt + build_system_hint(work_dir, access)
    tool_list = tools if tools is not None else TOOLS
    working: list[dict[str, Any]] = [dict(message) for message in messages]
    model_name = str(profile.get("model") or "")
    rounds = 0

    def stopped() -> bool:
        return stop_event is not None and stop_event.is_set()

    while True:
        if stopped():
            yield {"type": "done"}
            return
        if rounds >= max_rounds:
            notice = (
                f"（HARNESS 已达到最大轮数 {max_rounds}，自动停止。可以发送「继续」让我接着做，"
                "或在设置 → HARNESS 里调大「最大轮数」。）"
            )
            yield {
                "type": "assistant",
                "final": True,
                "message": {
                    "role": "assistant",
                    "content": notice,
                    "reasoning": "",
                    "tool_calls": [],
                    "usage": {},
                    "model": model_name,
                },
            }
            yield {"type": "done"}
            return
        rounds += 1
        logger and logger("HARNESS", f"round {rounds}/{max_rounds}")
        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        usage: dict[str, Any] = {}
        tool_calls: list[dict[str, Any]] = []
        try:
            for event in api.stream_chat(
                profile,
                working,
                stop_event,
                logger,
                prompt=harness_prompt,
                retry=retry,
                tools=tool_list,
            ):
                kind = event.get("type")
                if kind in ("content", "reasoning"):
                    if kind == "content":
                        text_parts.append(str(event.get("text") or ""))
                    else:
                        reasoning_parts.append(str(event.get("text") or ""))
                    yield event
                elif kind == "usage":
                    usage = event.get("usage") or usage
                    yield event
                elif kind == "retry":
                    yield event
                elif kind == "tool_calls":
                    tool_calls = list(event.get("tool_calls") or [])
                elif kind == "error":
                    raise api.ApiError(str(event.get("message") or "错误"))
                elif kind == "done":
                    pass
        except api.ApiError:
            if stopped():
                yield {"type": "done"}
                return
            raise
        content = "".join(text_parts)
        reasoning = "".join(reasoning_parts)
        message = {
            "role": "assistant",
            "content": content,
            "reasoning": reasoning,
            "tool_calls": tool_calls,
            "usage": usage,
            "model": model_name,
        }
        yield {"type": "assistant", "message": message, "final": not tool_calls}
        if not tool_calls:
            yield {"type": "done"}
            return
        working.append(
            {
                "role": "assistant",
                "content": content,
                "reasoning": reasoning,
                "tool_calls": tool_calls,
            }
        )
        for call in tool_calls:
            call_id = str(call.get("id") or "")
            name = str(call.get("name") or "")
            raw_arguments = call.get("arguments") or "{}"
            if stopped():
                result = _denied("用户已停止，未执行该工具。", blocked=True)
                yield {
                    "type": "tool_result",
                    "id": call_id,
                    "name": name,
                    "arguments": {},
                    "content": result["content"],
                    "ok": False,
                    "admin_required": False,
                    "blocked": True,
                }
                working.append(
                    {"role": "tool", "tool_call_id": call_id, "name": name, "content": result["content"]}
                )
                continue
            args, arg_error = parse_arguments(raw_arguments)
            if arg_error:
                result = _fail(arg_error)
                yield {
                    "type": "tool_result",
                    "id": call_id,
                    "name": name,
                    "arguments": {},
                    "content": result["content"],
                    "ok": False,
                    "admin_required": False,
                    "blocked": False,
                }
                working.append(
                    {"role": "tool", "tool_call_id": call_id, "name": name, "content": result["content"]}
                )
                continue
            yield {
                "type": "tool_start",
                "id": call_id,
                "name": name,
                "arguments": args,
                "arguments_text": str(raw_arguments),
            }
            violation = workspace_violation(name, args, work_dir, access)
            precheck = None if admin_fn() or violation else precheck_admin(name, args, work_dir)
            approved = True
            if precheck is None and violation is None and approver is not None:
                try:
                    approved = bool(approver(name, args))
                except Exception as exc:
                    logger and logger("HARNESS", f"approver failed: {exc}")
                    approved = False
            if not approved:
                result = _denied("用户拒绝了这次工具调用，工具没有执行。", blocked=True)
            elif violation is not None:
                result = _workspace_denied(violation)
            elif precheck is not None:
                result = _admin_required(f"未执行：{precheck}。请在以管理员身份运行的 Pro 里重试。")
            else:
                result = execute_tool(
                    name,
                    args,
                    work_dir,
                    stop_event=stop_event,
                    admin_fn=admin_fn,
                    access_mode=access,
                )
            yield {
                "type": "tool_result",
                "id": call_id,
                "name": name,
                "arguments": args,
                "content": result["content"],
                "ok": bool(result.get("ok")),
                "admin_required": bool(result.get("admin_required")),
                "blocked": bool(result.get("blocked")),
            }
            if result.get("admin_required"):
                yield {
                    "type": "admin_required",
                    "message": ADMIN_MESSAGE,
                    "tool": name,
                    "detail": result.get("content", ""),
                }
            working.append(
                {"role": "tool", "tool_call_id": call_id, "name": name, "content": result["content"]}
            )
