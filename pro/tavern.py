"""酒馆（SillyTavern）JSON 提取

只做离线解析：角色卡 JSON、聊天 JSONL
不连接酒馆，不调用任何接口
"""

from __future__ import annotations

import json
from typing import Any


def _card(data: Any) -> dict[str, Any]:
    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        return data["data"]
    if isinstance(data, dict):
        return data
    return {}


def character_markdown(data: Any) -> str:
    card = _card(data)
    if not card:
        raise ValueError("这不是角色卡 JSON")
    name = str(card.get("name") or "未命名角色")
    lines = [f"# 角色卡：{name}", ""]
    for label, key in (
        ("创建者", "creator"),
        ("版本", "character_version"),
        ("标签", "tags"),
        ("描述", "description"),
        ("性格", "personality"),
        ("场景", "scenario"),
        ("开场白", "first_mes"),
        ("示例对话", "mes_example"),
        ("作者备注", "creator_notes"),
        ("系统提示词", "system_prompt"),
        ("历史后指令", "post_history_instructions"),
    ):
        value = card.get(key)
        if not value:
            continue
        if isinstance(value, list):
            value = "、".join(str(item) for item in value)
        lines.extend([f"## {label}", "", str(value).strip(), ""])
    greetings = card.get("alternate_greetings") or []
    if greetings:
        lines.extend(["## 备选开场白", ""])
        for index, greeting in enumerate(greetings, 1):
            lines.extend([f"### {index}", "", str(greeting).strip(), ""])
    book = card.get("character_book") or {}
    entries = book.get("entries") if isinstance(book, dict) else None
    if entries:
        lines.extend(["## 世界书", ""])
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            keys = entry.get("keys") or entry.get("key") or []
            if isinstance(keys, str):
                keys = [keys]
            content = str(entry.get("content") or "").strip()
            lines.append(f"- 关键词：{'、'.join(str(k) for k in keys) or '（无）'}")
            if content:
                lines.append(f"  {content}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def chat_messages(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        raw = data.get("messages") or data.get("chat") or []
    elif isinstance(data, list):
        raw = data
    else:
        return []
    messages = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        text = item.get("mes") or item.get("message") or item.get("content")
        if text is None:
            continue
        is_user = bool(item.get("is_user"))
        role = str(item.get("role") or ("user" if is_user else "assistant"))
        messages.append(
            {
                "role": role if role in ("user", "assistant", "system") else "assistant",
                "content": str(text),
                "name": str(item.get("name") or ""),
                "ts": str(item.get("send_date") or ""),
            }
        )
    return messages


def parse_chat_jsonl(text: str) -> list[dict[str, Any]]:
    items = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            items.append(value)
    return chat_messages(items)


def chat_markdown(messages: list[dict[str, Any]]) -> str:
    if not messages:
        raise ValueError("没有提取到聊天消息")
    lines = ["# 酒馆聊天提取", ""]
    for message in messages:
        who = message.get("name") or ("你" if message.get("role") == "user" else "AI")
        lines.extend([f"## {who}", "", str(message.get("content") or "").strip(), ""])
    return "\n".join(lines).rstrip() + "\n"


def load_chat_file(path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if path.suffix.lower() == ".jsonl":
        return parse_chat_jsonl(text)
    try:
        return chat_messages(json.loads(text))
    except json.JSONDecodeError:
        return parse_chat_jsonl(text)
