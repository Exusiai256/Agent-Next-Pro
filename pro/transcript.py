"""对话导入导出：Agent Next Text / JSON / DeepSeek / Markdown"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


class ImportError_(Exception):
    pass


_OPEN = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\{\s*[\[{]?\s*\(\s*$", re.MULTILINE
)
_CLOSE = re.compile(r"^\s*\)\]\}\s*$")
_BLOCK_TAIL = re.compile(r"^\s*\{\s*[\[{]?\s*\(\s*$")
_TURN = re.compile(r"^\s*\d+(?:-\d+)*\s*$")
_BARE_KEY = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*$")
_ESCAPED = re.compile(r"^\\(?=\\*\s*\)\]\}\s*$)")
_INLINE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\{\s*[\[{]?\s*\((.*)\)\]\}\s*$",
    re.MULTILINE,
)
_TERMINATOR = re.compile(r"\\*\s*\)\]\}\s*")


def _escape(text: str) -> str:
    lines = str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join("\\" + line if _TERMINATOR.fullmatch(line) else line for line in lines)


def _block(key: str, text: str) -> str:
    return f"{key}{{[(\n{_escape(text.strip(chr(10)))}\n)]}}"


def render_ant(
    title: str,
    messages: list[dict[str, Any]],
    notes: str = "",
    api: str = "",
    prompt: str = "",
) -> str:
    title = " ".join(str(title or "未命名对话").split())
    parts = [f"title{{[({title or '未命名对话'})]}}"]
    parts.append(f"API{{[({api.strip() or '默认配置'})]}}")
    parts.append("version{[(Universal)]}")
    if prompt and prompt.strip():
        parts.append(_block("Prompt", prompt.strip()))
    note_lines = [notes.strip()] if notes.strip() else []
    note_lines.append("格式：Agent Next Text Universal")
    parts.append(_block("ConversationNotes", "\n".join(note_lines)))
    parts.append("Start")
    turns: list[dict[str, list]] = []
    for message in messages:
        role = message.get("role")
        if role == "user":
            turns.append({"user": [message], "assistant": []})
        elif role == "assistant":
            if not turns:
                turns.append({"user": [], "assistant": []})
            turns[-1]["assistant"].append(message)
    for index, turn in enumerate(turns, 1):
        parts.append(str(index))
        for message in turn["user"]:
            if str(message.get("content") or "").strip():
                parts.append(_block("user", str(message["content"])))
        thinking = "\n\n".join(
            str(m.get("reasoning") or "").strip()
            for m in turn["assistant"]
            if str(m.get("reasoning") or "").strip()
        )
        main = "\n\n".join(
            str(m.get("content") or "").strip()
            for m in turn["assistant"]
            if str(m.get("content") or "").strip()
        )
        error = "\n\n".join(
            str(m.get("error") or "").strip()
            for m in turn["assistant"]
            if str(m.get("error") or "").strip()
        )
        if thinking:
            parts.append(_block("AIthinking", thinking))
        if main:
            parts.append(_block("AImaintext", main))
        if error:
            parts.append(_block("error", error))
    parts.append("End")
    return "\n".join(parts) + "\n"


def _looks_like_ant(text: str) -> bool:
    return bool(
        _OPEN.search(text)
        or _INLINE.search(text)
        or _TURN.search(text)
        or re.search(r"(?m)^\s*(Start|End)\s*$", text)
    )


def parse_ant(text: str) -> tuple[str, list[dict[str, Any]], str]:
    records: list[tuple[str, str]] = []
    key = None
    pending = None
    buffer: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if key is not None:
            if _CLOSE.match(line):
                records.append((key, "\n".join(buffer).strip("\n")))
                key = None
                buffer = []
            elif _ESCAPED.match(line):
                buffer.append(line[1:])
            else:
                buffer.append(line)
            continue
        if not line.strip():
            continue
        if pending is not None:
            if _BLOCK_TAIL.match(line):
                key = pending
                pending = None
                buffer = []
                continue
            pending = None
        if _TURN.match(line):
            records.append(("__turn__", line.strip()))
            continue
        inline = _INLINE.match(line)
        if inline:
            records.append((inline.group(1), inline.group(2).strip()))
            continue
        opener = _OPEN.match(line)
        if opener:
            key = opener.group(1)
            buffer = []
            continue
        bare = _BARE_KEY.match(line)
        if bare:
            pending = bare.group(1)
    if key is not None:
        raise ImportError_("文件里的块没有收尾")
    title = ""
    notes = ""
    prompt = ""
    turns: list[dict[str, Any]] = []
    current = None
    for field, value in records:
        name = field.lower()
        if field == "__turn__":
            current = {"user": [], "thinking": "", "main": "", "error": ""}
            turns.append(current)
            continue
        if name == "title" and not title:
            title = value.strip()
        elif name in ("prompt", "systemprompt"):
            prompt = value.strip()
        elif name in ("conversationnotes", "notes"):
            notes = value
        elif name in ("api", "version"):
            continue
        elif name == "turn":
            current = {"user": [], "thinking": "", "main": "", "error": ""}
            turns.append(current)
        elif current is not None:
            if name == "user":
                current["user"].append(value)
            elif name in ("aimaintext", "aitext", "assistant"):
                current["main"] = (current["main"] + "\n\n" + value).strip()
            elif name == "aithinking":
                current["thinking"] = value
            elif name == "error":
                current["error"] = value
    messages = []
    systems: list[str] = []
    for turn in turns:
        systems.extend(turn.get("system") or [])
        for user in turn["user"]:
            if user.strip():
                messages.append({"role": "user", "content": user.strip()})
        if turn["main"] or turn["thinking"]:
            messages.append(
                {
                    "role": "assistant",
                    "content": turn["main"].strip(),
                    "reasoning": turn["thinking"].strip(),
                }
            )
    if not prompt and systems:
        prompt = "\n\n".join(text.strip() for text in systems if text.strip())
    if not messages:
        raise ImportError_("文件里没有对话")
    return title or "未命名对话", messages, notes, prompt


def _content(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(
            str(item.get("text") if isinstance(item, dict) else item)
            for item in value
            if (item.get("text") if isinstance(item, dict) else item)
        )
    return str(value or "")


def parse_json_conversation(data: Any) -> tuple[str, list[dict[str, Any]], str, str]:
    prompt = ""
    if isinstance(data, list):
        title = ""
        raw = data
    elif isinstance(data, dict):
        title = str(data.get("title") or "")
        prompt = str(
            data.get("prompt")
            or data.get("system_prompt")
            or data.get("systemPrompt")
            or ""
        ).strip()
        raw = data.get("messages") or data.get("conversation") or []
    else:
        raise ImportError_("JSON 结构不认识")
    messages = []
    if raw and isinstance(raw[0], dict) and "fragments" in raw[0]:
        by_id = {str(m.get("id")): m for m in raw if isinstance(m, dict)}
        leaf = data.get("current_message_id") if isinstance(data, dict) else None
        chain = []
        seen = set()
        while leaf is not None and str(leaf) in by_id and str(leaf) not in seen:
            seen.add(str(leaf))
            message = by_id[str(leaf)]
            chain.append(message)
            leaf = message.get("parent_id")
        chain.reverse()
        active = chain or raw
        for message in active:
            role = str(message.get("role") or "").lower()
            if role not in ("user", "assistant"):
                continue
            thinking = ""
            main = ""
            for fragment in message.get("fragments") or []:
                kind = fragment.get("type")
                if kind == "THINK":
                    thinking += str(fragment.get("content") or "")
                elif kind in ("RESPONSE", "TEMPLATE_RESPONSE"):
                    main += str(fragment.get("content") or "")
                elif kind == "REQUEST":
                    main += str(fragment.get("content") or "")
            if role == "user":
                messages.append({"role": "user", "content": main.strip()})
            elif main or thinking:
                messages.append(
                    {"role": "assistant", "content": main.strip(), "reasoning": thinking}
                )
    else:
        for item in raw:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "")
            if role not in ("user", "assistant", "system"):
                continue
            messages.append(
                {
                    "role": role,
                    "content": _content(item.get("content")),
                    "reasoning": _content(item.get("reasoning") or ""),
                }
            )
    if not messages:
        raise ImportError_("JSON 里没有可导入的消息")
    return title or "未命名对话", messages, "", prompt


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def load_conversation(path: Path | str) -> tuple[str, list[dict[str, Any]], str, str]:
    file = Path(path)
    text = _decode(file.read_bytes())
    if _looks_like_ant(text):
        return parse_ant(text)
    try:
        return parse_json_conversation(json.loads(text))
    except (json.JSONDecodeError, ImportError_) as exc:
        raise ImportError_(f"认不出这个文件：{exc}") from exc


def render_markdown(title: str, messages: list[dict[str, Any]]) -> str:
    lines = [f"# {title}", ""]
    for message in messages:
        role = "你" if message.get("role") == "user" else "Agent Next"
        lines.append(f"## {role}")
        reasoning = str(message.get("reasoning") or "").strip()
        if reasoning:
            lines.append("> 思考：" + reasoning.replace("\n", "\n> "))
            lines.append("")
        lines.append(str(message.get("content") or "").strip())
        lines.append("")
    return "\n".join(lines)


def render_high_compat(
    title: str,
    messages: list[dict[str, Any]],
    notes: str = "",
    api: str = "",
    prompt: str = "",
) -> str:
    """高兼容格式：标准 JSON，给外部工具用"""
    import datetime

    payload = {
        "format": "Agent Next High Compatibility",
        "version": 1,
        "title": title or "未命名对话",
        "api": api,
        "notes": notes,
        "prompt": prompt,
        "exported_at": datetime.datetime.now().astimezone().isoformat(
            timespec="seconds"
        ),
        "messages": [
            {
                "role": str(message.get("role") or "user"),
                "content": str(message.get("content") or ""),
                "reasoning": str(message.get("reasoning") or ""),
                "error": str(message.get("error") or ""),
                "attachments": message.get("attachments") or [],
            }
            for message in messages
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
