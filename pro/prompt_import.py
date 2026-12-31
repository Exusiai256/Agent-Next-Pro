from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Any

from .office_text import extract_office_text, is_office


SYSTEM_KEYS = (
    "system_prompt",
    "systemprompt",
    "system",
    "instructions",
    "instruction",
    "prompt",
)

CARD_KEYS = (
    "description",
    "personality",
    "scenario",
    "first_mes",
    "mes_example",
    "creator_notes",
    "post_history_instructions",
)


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _strip_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    meta: dict[str, str] = {}
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
        match = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", lines[index])
        if match:
            value = match.group(2).strip().strip("\"'")
            meta[match.group(1).lower()] = value
    if end is None:
        return {}, text
    return meta, "\n".join(lines[end + 1 :]).strip()


def _find_system(value: Any) -> tuple[str, str]:
    if isinstance(value, dict):
        for key in SYSTEM_KEYS:
            for actual, candidate in value.items():
                if str(actual).lower() == key and isinstance(candidate, str):
                    if candidate.strip():
                        return candidate.strip(), str(value.get("name") or "")
        for key in ("assistants", "assistant", "data", "skill"):
            if key in value:
                found = _find_system(value[key])
                if found[0]:
                    return found
        for candidate in value.values():
            if isinstance(candidate, (dict, list)):
                found = _find_system(candidate)
                if found[0]:
                    return found
    elif isinstance(value, list):
        for item in value:
            found = _find_system(item)
            if found[0]:
                return found
    return "", ""


def _compose_card(card: dict[str, Any]) -> str:
    name = str(card.get("name") or "").strip()
    lines = []
    if name:
        lines.append(f"# {name}")
    labels = {
        "description": "描述",
        "personality": "性格",
        "scenario": "场景",
        "first_mes": "开场白",
        "mes_example": "示例对话",
        "creator_notes": "作者备注",
        "post_history_instructions": "历史后指令",
    }
    for key in CARD_KEYS:
        value = card.get(key)
        if isinstance(value, str) and value.strip():
            lines.extend([f"## {labels[key]}", "", value.strip(), ""])
    return "\n".join(lines).strip()


def _from_json(value: Any) -> tuple[str, str]:
    prompt, name = _find_system(value)
    if prompt:
        return prompt, name
    if isinstance(value, dict):
        payload = value.get("data") if isinstance(value.get("data"), dict) else value
        card = _compose_card(payload)
        if card:
            return card, str(payload.get("name") or "")
    raise ValueError("JSON 里没有找到系统提示词")


def extract_prompt(path: Path | str) -> tuple[str, str]:
    file = Path(path)
    if is_office(file):
        text = extract_office_text(file)
        if not text.strip():
            raise ValueError("未从该 Office 文档中读取到文字内容")
        return text.strip(), file.stem
    if file.suffix.lower() == ".zip":
        with zipfile.ZipFile(file) as archive:
            names = [
                name
                for name in archive.namelist()
                if name.lower().endswith(("skill.md", ".md", ".txt", ".json", ".yaml", ".yml"))
            ]
            if not names:
                raise ValueError("压缩包里没有提示词文件")
            names.sort(key=lambda name: (not name.lower().endswith("skill.md"), len(name)))
            return extract_prompt_text(_decode(archive.read(names[0])), file.stem)
    return extract_prompt_text(_decode(file.read_bytes()), file.stem)


def extract_prompt_text(text: str, fallback_name: str = "导入的提示词") -> tuple[str, str]:
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    meta, body = _strip_frontmatter(text)
    if body and not text.lstrip().startswith("{"):
        return body, meta.get("name") or fallback_name
    stripped = text.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            value = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON 解析失败：{exc}") from exc
        prompt, name = _from_json(value)
        return prompt, name or meta.get("name") or fallback_name
    if body and body != stripped:
        return body, meta.get("name") or fallback_name
    if not stripped:
        raise ValueError("文件是空的")
    return stripped, meta.get("name") or fallback_name
