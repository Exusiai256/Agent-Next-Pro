"""模型接口适配：OpenAI 兼容 / Claude（Anthropic）Messages / xAI，Pro 版走 httpx"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Callable, Iterator

import httpx


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def mask_key(value: str) -> str:
    value = str(value or "")
    if len(value) <= 8:
        return "*" * len(value)
    return value[:4] + "…" + value[-4:]


API_STYLES = ("openai", "anthropic", "xai")
ANTHROPIC_VERSION = "2023-06-01"


def provider_style(profile: dict[str, Any] | None) -> str:
    """读取 profile.api_style 并归一化；未知值一律回退到 OpenAI 兼容。"""
    raw = str((profile or {}).get("api_style") or "openai").strip().lower()
    if raw in ("anthropic", "claude"):
        return "anthropic"
    if raw in ("xai", "x-ai", "grok"):
        return "xai"
    return "openai"


def _bare_xai_base(base: str) -> str:
    """xAI 官方地址只写了主机名时补 /v1；用户自定义的完整路径保持原样。"""
    if re.fullmatch(r"https?://api\.x\.ai", base):
        return base + "/v1"
    return base


def endpoint(base_url: str, style: str = "openai") -> str:
    base = str(base_url or "").strip().rstrip("/")
    if not base:
        raise ApiError("接口地址是空的")
    if style == "anthropic":
        if base.endswith("/messages"):
            return base
        if base.endswith("/v1"):
            return base + "/messages"
        return base + "/v1/messages"
    if style == "xai":
        base = _bare_xai_base(base)
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def models_endpoint(base_url: str, style: str = "openai") -> str:
    base = str(base_url or "").strip().rstrip("/")
    if style == "anthropic":
        if base.endswith("/messages"):
            base = base[: -len("/messages")]
        if base.endswith("/models"):
            return base
        if base.endswith("/v1"):
            return base + "/models"
        return base + "/v1/models"
    if style == "xai":
        base = _bare_xai_base(base)
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    return base + "/models"


def _message_content(message: dict[str, Any]) -> Any:
    content = str(message.get("content") or "")
    attachments = message.get("attachments") or []
    images: list[dict[str, Any]] = []
    extra_text: list[str] = []
    for attachment in attachments:
        kind = attachment.get("kind")
        name = attachment.get("name") or "附件"
        if kind == "image" and attachment.get("data_url"):
            images.append(
                {
                    "type": "image_url",
                    "image_url": {"url": attachment["data_url"]},
                }
            )
        elif kind == "text" and attachment.get("text"):
            extra_text.append(f"\n\n--- 文件：{name} ---\n{attachment['text']}")
        elif kind == "binary" and attachment.get("data_url"):
            size = int(attachment.get("size") or 0)
            mime = attachment.get("mime") or "application/octet-stream"
            extra_text.append(
                f"\n\n--- 文件：{name}（{mime}，{size} 字节，base64）---\n"
                f"{attachment['data_url']}"
            )
    if extra_text:
        content += "".join(extra_text)
    if not images:
        return content
    parts: list[dict[str, Any]] = []
    if content:
        parts.append({"type": "text", "text": content})
    parts.extend(images)
    return parts


def _wire_tool_calls(raw: Any) -> list[dict[str, Any]]:
    """把库里的 [{id,name,arguments}] 转回接口要的 tool_calls 结构"""
    result: list[dict[str, Any]] = []
    for call in raw or []:
        if not isinstance(call, dict):
            continue
        function = call.get("function") if isinstance(call.get("function"), dict) else {}
        name = str(function.get("name") or call.get("name") or "")
        arguments = function.get("arguments", call.get("arguments", "{}"))
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments, ensure_ascii=False)
        if not name:
            continue
        result.append(
            {
                "id": str(call.get("id") or ""),
                "type": "function",
                "function": {"name": name, "arguments": arguments or "{}"},
            }
        )
    return result


def _anthropic_media_block(attachment: dict[str, Any]) -> dict[str, Any] | None:
    """把 OpenAI 风格的 image_url data URL 转成 Anthropic base64 image block。"""
    data_url = str(attachment.get("data_url") or "")
    match = re.match(r"^data:([^;,]+);base64,(.*)$", data_url, re.S)
    if not match:
        return None
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": match.group(1) or attachment.get("mime") or "image/png",
            "data": match.group(2),
        },
    }


def _anthropic_message_blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    """把库里的 user/assistant/tool 消息转成 Anthropic content blocks。"""
    role = str(message.get("role") or "")
    if role == "tool":
        text = str(message.get("content") or "")
        return [
            {
                "type": "tool_result",
                "tool_use_id": str(message.get("tool_call_id") or ""),
                "content": text if text else "（无输出）",
            }
        ]
    text = str(message.get("content") or "")
    extra_text: list[str] = []
    images: list[dict[str, Any]] = []
    for attachment in message.get("attachments") or []:
        kind = attachment.get("kind")
        name = attachment.get("name") or "附件"
        if kind == "image":
            block = _anthropic_media_block(attachment)
            if block:
                images.append(block)
        elif kind == "text" and attachment.get("text"):
            extra_text.append(f"\n\n--- 文件：{name} ---\n{attachment['text']}")
        elif kind == "binary" and attachment.get("data_url"):
            size = int(attachment.get("size") or 0)
            mime = attachment.get("mime") or "application/octet-stream"
            extra_text.append(
                f"\n\n--- 文件：{name}（{mime}，{size} 字节，base64）---\n"
                f"{attachment['data_url']}"
            )
    if extra_text:
        text += "".join(extra_text)
    blocks: list[dict[str, Any]] = []
    if role == "assistant":
        calls = _wire_tool_calls(message.get("tool_calls") or [])
        if text.strip():
            blocks.append({"type": "text", "text": text})
        for index, call in enumerate(calls):
            raw_arguments = call["function"]["arguments"]
            try:
                parsed = json.loads(raw_arguments) if raw_arguments else {}
            except (TypeError, ValueError):
                parsed = {}
            if not isinstance(parsed, dict):
                parsed = {"value": parsed}
            blocks.append(
                {
                    "type": "tool_use",
                    "id": call["id"] or f"call_{index}",
                    "name": call["function"]["name"],
                    "input": parsed,
                }
            )
        return blocks
    if text.strip():
        blocks.append({"type": "text", "text": text})
    blocks.extend(images)
    return blocks


def _anthropic_messages(
    profile: dict[str, Any],
    messages: list[dict[str, Any]],
    prompt: str | None = None,
) -> dict[str, Any]:
    """生成 Anthropic Messages 请求里的 system 与 messages（相邻同角色已合并）。"""
    system_parts: list[str] = []
    system_prompt = str(
        prompt if prompt is not None else profile.get("system_prompt") or ""
    ).strip()
    if system_prompt:
        system_parts.append(system_prompt)
    result: list[dict[str, Any]] = []
    for message in messages:
        role = str(message.get("role") or "")
        if role == "system":
            text = str(message.get("content") or "").strip()
            if text:
                system_parts.append(text)
            continue
        if role == "tool":
            wire_role = "user"
        elif role in ("user", "assistant"):
            wire_role = role
        else:
            continue
        blocks = _anthropic_message_blocks(message)
        if not blocks:
            continue
        # Anthropic 要求 user/assistant 交替：相邻同角色（含连续 tool_result）合并到同一条消息。
        if result and result[-1]["role"] == wire_role:
            result[-1]["content"].extend(blocks)
            continue
        result.append({"role": wire_role, "content": list(blocks)})
    wire: dict[str, Any] = {"messages": result}
    if system_parts:
        wire["system"] = "\n\n".join(system_parts)
    return wire


def _anthropic_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """OpenAI function 工具定义 → Anthropic {name, description, input_schema}。"""
    result: list[dict[str, Any]] = []
    for tool in tools or []:
        if not isinstance(tool, dict):
            continue
        function = tool.get("function") if isinstance(tool.get("function"), dict) else tool
        name = str(function.get("name") or "")
        if not name:
            continue
        parameters = function.get("parameters")
        if not isinstance(parameters, dict):
            parameters = {"type": "object", "properties": {}}
        item: dict[str, Any] = {
            "name": name,
            "description": str(function.get("description") or ""),
            "input_schema": parameters,
        }
        result.append(item)
    return result


def api_messages(
    profile: dict[str, Any],
    messages: list[dict[str, Any]],
    prompt: str | None = None,
) -> Any:
    if provider_style(profile) == "anthropic":
        # Anthropic 风格返回 {"system": ..., "messages": [...]}，便于 payload 直接取用。
        return _anthropic_messages(profile, messages, prompt)
    result: list[dict[str, Any]] = []
    system_prompt = str(
        prompt if prompt is not None else profile.get("system_prompt") or ""
    ).strip()
    if system_prompt:
        result.append({"role": "system", "content": system_prompt})
    # HARNESS 的历史里带 tool_calls / tool 时才按工具协议发；普通对话保持老样子合并。
    has_tools = any(
        str(message.get("role") or "") == "tool"
        or (str(message.get("role") or "") == "assistant" and message.get("tool_calls"))
        for message in messages
    )
    if has_tools:
        for message in messages:
            role = str(message.get("role") or "")
            if role == "tool":
                content = str(message.get("content") or "")
                item: dict[str, Any] = {
                    "role": "tool",
                    "tool_call_id": str(message.get("tool_call_id") or ""),
                    "content": content if content else "（无输出）",
                }
                result.append(item)
                continue
            if role not in ("user", "assistant"):
                continue
            calls = _wire_tool_calls(message.get("tool_calls") or [])
            content = _message_content(message)
            text = content if isinstance(content, str) else content
            if calls:
                item = {
                    "role": "assistant",
                    "content": text if isinstance(text, str) else "",
                    "tool_calls": calls,
                }
                result.append(item)
                continue
            if not content or (isinstance(content, str) and not content.strip()):
                continue
            result.append({"role": role, "content": content})
        return result
    for message in messages:
        role = str(message.get("role") or "")
        if role not in ("user", "assistant"):
            continue
        content = _message_content(message)
        if not content or (isinstance(content, str) and not content.strip()):
            continue
        if result and result[-1]["role"] == role:
            previous = result[-1]["content"]
            if isinstance(previous, str) and isinstance(content, str):
                result[-1]["content"] = previous + "\n\n" + content
                continue
        result.append({"role": role, "content": content})
    return result


def payload(
    profile: dict[str, Any],
    messages: list[dict[str, Any]],
    prompt: str | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if provider_style(profile) == "anthropic":
        wire = _anthropic_messages(profile, messages, prompt)
        result: dict[str, Any] = {
            "model": profile.get("model"),
            "messages": wire["messages"],
            "max_tokens": int(profile.get("max_tokens") or 4096),
            "temperature": float(profile.get("temperature") or 0.7),
            "top_p": float(profile.get("top_p") or 1.0),
            "stream": bool(profile.get("stream", 1)),
        }
        if wire.get("system"):
            result["system"] = wire["system"]
        if tools:
            wire_tools = _anthropic_tools(tools)
            if wire_tools:
                result["tools"] = wire_tools
                result["tool_choice"] = {"type": "auto"}
        # Anthropic 不认 reasoning_effort / enable_thinking / send_thinking_off，一律不下发。
        return result
    result = {
        "model": profile.get("model"),
        "messages": api_messages(profile, messages, prompt),
        "max_tokens": int(profile.get("max_tokens") or 4096),
        "temperature": float(profile.get("temperature") or 0.7),
        "top_p": float(profile.get("top_p") or 1.0),
        "stream": bool(profile.get("stream", 1)),
    }
    if tools:
        result["tools"] = tools
        result["tool_choice"] = "auto"
    effort = str(profile.get("reasoning_effort") or "off").lower()
    if effort in ("low", "medium", "high", "max"):
        result["reasoning_effort"] = effort
    elif bool(profile.get("send_thinking_off", 0)):
        result["enable_thinking"] = False
    return result


def headers(profile: dict[str, Any]) -> dict[str, str]:
    result = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream, application/json",
        "User-Agent": "AgentNextPro/1.0",
    }
    if provider_style(profile) == "anthropic":
        result["anthropic-version"] = ANTHROPIC_VERSION
        if profile.get("api_key"):
            result["x-api-key"] = str(profile["api_key"])
        return result
    if profile.get("api_key"):
        result["Authorization"] = "Bearer " + str(profile["api_key"])
    return result


def estimate_tokens(text: str) -> int:
    cjk = len(re.findall(r"[\u3400-\u9fff]", text))
    return max(1, int(cjk * 1.05 + max(0, len(text) - cjk) / 4))


def limit_context(
    messages: list[dict[str, Any]], limit: int
) -> tuple[list[dict[str, Any]], bool]:
    """按整轮裁剪，只算真正会发送的正文；至少保留最后一轮"""
    limit = max(2000, int(limit or 160000))


    def cost(message: dict[str, Any]) -> int:
        value = estimate_tokens(str(message.get("content") or ""))
        for attachment in message.get("attachments") or []:
            if attachment.get("kind") == "image":
                value += 4000
            else:
                value += estimate_tokens(str(attachment.get("text") or ""))
        return value

    turns: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for message in messages:
        if message.get("role") == "user" and current:
            turns.append(current)
            current = []
        current.append(message)
    if current:
        turns.append(current)

    kept_turns: list[list[dict[str, Any]]] = []
    total = 0
    for turn in reversed(turns):
        turn_cost = sum(cost(message) for message in turn)
        if kept_turns and total + turn_cost > limit:
            break
        kept_turns.append(turn)
        total += turn_cost
    kept_turns.reverse()
    kept = [message for turn in kept_turns for message in turn]
    return kept, len(kept) != len(messages)


Logger = Callable[[str, str], None]


def _log(logger: Logger | None, tag: str, text: str) -> None:
    if logger:
        logger(tag, text)


def _friendly_error(status: int, body: str) -> str:
    hints = {
        400: "请求被拒了，参数可能不对",
        401: "API Key 不对或过期了",
        403: "这个 Key 没有调用该模型的权限",
        404: "接口地址或模型名找不到",
        429: "被限流了，等一会儿再试",
        500: "服务端内部错误",
        502: "网关没接住，可能对方在维护",
        503: "服务暂时不可用",
    }
    text = hints.get(status, f"HTTP {status}")
    body = " ".join(str(body or "").split())[:2000]
    if body:
        text += "\n服务端原话：" + body
    return text


def _stream_chat_with_fallback(
    profile: dict[str, Any],
    messages: list[dict[str, Any]],
    stop_event: threading.Event | None = None,
    logger: Logger | None = None,
    prompt: str | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> Iterator[dict[str, Any]]:
    if provider_style(profile) == "anthropic":
        # Anthropic 请求体不带 thinking 字段，也不做“去掉 thinking 再试”的回退。
        yield from _stream_chat_once(profile, messages, stop_event, logger, prompt, tools=tools)
        return
    effort = str(profile.get("reasoning_effort") or "off").lower()
    thinking_sent = effort in ("low", "medium", "high", "max") or bool(
        profile.get("send_thinking_off", 0)
    )
    try:
        yield from _stream_chat_once(profile, messages, stop_event, logger, prompt, tools=tools)
        return
    except ApiError as exc:
        if exc.status not in (400, 404, 422) or not thinking_sent:
            raise
        message = str(exc).lower()
        if any(
            marker in message
            for marker in (
                "context_length",
                "context length",
                "maximum context",
                "too many tokens",
                "token limit",
                "context window",
            )
        ):
            raise
        logger and logger("HTTP", "retry without thinking fields")
        fallback = dict(profile)
        fallback["reasoning_effort"] = "off"
        fallback["send_thinking_off"] = False
        yield from _stream_chat_once(fallback, messages, stop_event, logger, prompt, tools=tools)


RETRYABLE_STATUS = (408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524, 529)


def stream_chat(
    profile: dict[str, Any],
    messages: list[dict[str, Any]],
    stop_event: threading.Event | None = None,
    logger: Logger | None = None,
    prompt: str | None = None,
    retry: dict[str, Any] | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> Iterator[dict[str, Any]]:
    """外层自动重试：只在还没吐出任何文字前，对断线、限流和 5xx 再试。

    已经收到半截正文就不重来，免得同一段回答在界面上出现两遍。
    """
    options = retry or {}
    enabled = bool(options.get("enabled", False))
    max_retries = max(0, int(options.get("count", 0) or 0)) if enabled else 0
    delay = max(0.0, float(options.get("delay", 2.0) or 0.0))
    attempt = 0
    while True:
        received = False
        try:
            for event in _stream_chat_with_fallback(
                profile, messages, stop_event, logger, prompt, tools=tools
            ):
                kind = event.get("type")
                if kind in ("content", "reasoning") and event.get("text"):
                    received = True
                yield event
            return
        except ApiError as exc:
            stopped = stop_event is not None and stop_event.is_set()
            retryable = exc.status is None or exc.status in RETRYABLE_STATUS
            if received or stopped or not retryable or attempt >= max_retries:
                raise
            attempt += 1
            logger and logger(
                "RETRY", f"attempt {attempt}/{max_retries} in {delay:g}s: {exc}"
            )
            yield {
                "type": "retry",
                "attempt": attempt,
                "max": max_retries,
                "delay": delay,
                "message": str(exc),
            }
            if stop_event is not None:
                if stop_event.wait(delay):
                    yield {"type": "done"}
                    return
            else:
                time.sleep(delay)


def _normalize_tool_calls(raw: Any) -> list[dict[str, Any]]:
    """非流式响应里的 tool_calls 统一成 [{id,name,arguments}]"""
    result: list[dict[str, Any]] = []
    for index, call in enumerate(raw or []):
        if not isinstance(call, dict):
            continue
        function = call.get("function") if isinstance(call.get("function"), dict) else {}
        arguments = function.get("arguments", call.get("arguments", "{}"))
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments, ensure_ascii=False)
        name = str(function.get("name") or call.get("name") or "")
        if not name:
            continue
        result.append(
            {
                "id": str(call.get("id") or f"call_{index}"),
                "name": name,
                "arguments": arguments or "{}",
            }
        )
    return result


def _anthropic_usage_obj(usage: dict[str, Any]) -> dict[str, Any]:
    """Anthropic usage → UI 使用的 OpenAI 风格 token 字段。"""
    prompt_tokens = int(usage.get("input_tokens") or 0)
    completion_tokens = int(usage.get("output_tokens") or 0)
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }


def _anthropic_nonstream_events(
    obj: dict[str, Any], logger: Logger | None = None
) -> Iterator[dict[str, Any]]:
    """解析 Anthropic 非流式响应，产出统一事件。"""
    if obj.get("error"):
        error = obj["error"]
        message = error.get("message") if isinstance(error, dict) else error
        raise ApiError(str(message))
    saw_content = False
    for block in obj.get("content") or []:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "thinking":
            thinking = str(block.get("thinking") or "")
            if thinking:
                saw_content = True
                yield {"type": "reasoning", "text": thinking}
        elif kind == "text":
            text = str(block.get("text") or "")
            if text:
                saw_content = True
                yield {"type": "content", "text": text}
        elif kind == "tool_use":
            name = str(block.get("name") or "")
            if not name:
                continue
            arguments = block.get("input")
            if not isinstance(arguments, str):
                arguments = json.dumps(arguments if arguments is not None else {}, ensure_ascii=False)
            saw_content = True
            yield {
                "type": "tool_calls",
                "tool_calls": [
                    {
                        "id": str(block.get("id") or "call_0"),
                        "name": name,
                        "arguments": arguments or "{}",
                    }
                ],
            }
    if obj.get("usage"):
        yield {"type": "usage", "usage": _anthropic_usage_obj(obj["usage"])}
    if not saw_content:
        raise ApiError("远端返回了空内容，连接可能被关闭")
    yield {"type": "done"}


def _stream_anthropic_once(
    profile: dict[str, Any],
    messages: list[dict[str, Any]],
    stop_event: threading.Event | None = None,
    logger: Logger | None = None,
    prompt: str | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> Iterator[dict[str, Any]]:
    url = endpoint(profile.get("base_url", ""), "anthropic")
    data = payload(profile, messages, prompt, tools=tools)
    saw_content = False
    logger and logger("HTTP", "POST " + url)
    logger and logger("REQUEST", json.dumps(data, ensure_ascii=False, indent=2))
    timeout = httpx.Timeout(float(profile.get("timeout") or 120), connect=20)
    try:
        with httpx.Client(timeout=timeout) as client:
            with client.stream("POST", url, headers=headers(profile), json=data) as response:
                logger and logger("HTTP", f"{response.status_code} {response.reason_phrase}")
                if response.status_code >= 400:
                    body = response.read().decode("utf-8", "replace")
                    logger and logger("HTTP", body)
                    # Anthropic 的错误体通常是 {"type":"error","error":{"type","message"}}，
                    # 原样附在 _friendly_error 的“服务端原话”里，保留服务端原话。
                    raise ApiError(
                        _friendly_error(response.status_code, body),
                        status=response.status_code,
                    )
                content_type = response.headers.get("content-type", "")
                if "application/json" in content_type:
                    body = response.read().decode("utf-8", "replace")
                    logger and logger("RESPONSE", body)
                    obj = json.loads(body)
                    yield from _anthropic_nonstream_events(obj, logger)
                    return
                # Anthropic SSE：先按 content_block 的 index 记下每个 tool_use，input 是分片 JSON。
                pending_calls: dict[int, dict[str, Any]] = {}
                usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}
                usage_sent = False
                event_name = ""
                for line in response.iter_lines():
                    if stop_event is not None and stop_event.is_set():
                        logger and logger("STREAM", "stopped")
                        break
                    if not line:
                        event_name = ""
                        continue
                    logger and logger("SSE", line)
                    if line.startswith(":"):
                        continue
                    if line.startswith("event:"):
                        event_name = line[6:].strip()
                        continue
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    kind = str(chunk.get("type") or event_name or "")
                    if kind == "error" or chunk.get("error"):
                        error = chunk.get("error")
                        message = error.get("message") if isinstance(error, dict) else error
                        raise ApiError(str(message or "Anthropic 流式返回了错误"))
                    if kind == "message_start":
                        message = chunk.get("message") or {}
                        start_usage = message.get("usage") or {}
                        usage["input_tokens"] = int(
                            start_usage.get("input_tokens") or usage["input_tokens"] or 0
                        )
                        usage["output_tokens"] = int(
                            start_usage.get("output_tokens") or usage["output_tokens"] or 0
                        )
                    elif kind == "content_block_start":
                        index = int(chunk.get("index") or 0)
                        block = chunk.get("content_block") or {}
                        block_type = block.get("type")
                        if block_type == "tool_use":
                            initial = block.get("input")
                            if isinstance(initial, dict) and initial:
                                initial_text = json.dumps(initial, ensure_ascii=False)
                            else:
                                initial_text = ""
                            pending_calls[index] = {
                                "id": str(block.get("id") or ""),
                                "name": str(block.get("name") or ""),
                                "arguments": initial_text,
                            }
                            saw_content = True
                        elif block_type == "thinking":
                            thinking = str(block.get("thinking") or "")
                            if thinking:
                                saw_content = True
                                yield {"type": "reasoning", "text": thinking}
                        elif block_type == "text":
                            text = str(block.get("text") or "")
                            if text:
                                saw_content = True
                                yield {"type": "content", "text": text}
                    elif kind == "content_block_delta":
                        index = int(chunk.get("index") or 0)
                        delta = chunk.get("delta") or {}
                        delta_type = delta.get("type")
                        if delta_type == "text_delta":
                            text = str(delta.get("text") or "")
                            if text:
                                saw_content = True
                                yield {"type": "content", "text": text}
                        elif delta_type == "thinking_delta":
                            thinking = str(delta.get("thinking") or "")
                            if thinking:
                                saw_content = True
                                yield {"type": "reasoning", "text": thinking}
                        elif delta_type == "input_json_delta":
                            partial = delta.get("partial_json")
                            if partial is None:
                                continue
                            slot = pending_calls.setdefault(
                                index, {"id": "", "name": "", "arguments": ""}
                            )
                            slot["arguments"] += str(partial)
                    elif kind in ("message_delta",):
                        delta_usage = chunk.get("usage") or {}
                        if "input_tokens" in delta_usage:
                            usage["input_tokens"] = int(delta_usage.get("input_tokens") or 0)
                        if "output_tokens" in delta_usage:
                            usage["output_tokens"] = int(delta_usage.get("output_tokens") or 0)
                        if "input_tokens" in delta_usage or "output_tokens" in delta_usage:
                            yield {"type": "usage", "usage": _anthropic_usage_obj(usage)}
                            usage_sent = True
                    elif kind == "message_stop":
                        break
                    elif kind == "ping":
                        continue
                if stop_event is not None and stop_event.is_set():
                    yield {"type": "done"}
                    return
                if pending_calls:
                    calls = [
                        {
                            "id": slot["id"] or f"call_{index}",
                            "name": slot["name"],
                            "arguments": slot["arguments"] or "{}",
                        }
                        for index, slot in sorted(pending_calls.items())
                        if slot["name"]
                    ]
                    if calls:
                        saw_content = True
                        yield {"type": "tool_calls", "tool_calls": calls}
                if (usage["input_tokens"] or usage["output_tokens"]) and not usage_sent:
                    yield {"type": "usage", "usage": _anthropic_usage_obj(usage)}
                if not saw_content:
                    raise ApiError(
                        "远端关闭了连接，没有返回任何内容（服务端原话可能只在上面的控制台日志里）"
                    )
                yield {"type": "done"}
    except httpx.HTTPError as exc:
        logger and logger("ERROR", f"{type(exc).__name__}: {exc}")
        raise ApiError(f"连接失败（{type(exc).__name__}）：{exc}") from exc
    except ApiError:
        raise
    except Exception as exc:
        logger and logger("ERROR", str(exc))
        raise ApiError(f"请求失败：{exc}") from exc


def _stream_chat_once(
    profile: dict[str, Any],
    messages: list[dict[str, Any]],
    stop_event: threading.Event | None = None,
    logger: Logger | None = None,
    prompt: str | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> Iterator[dict[str, Any]]:
    if provider_style(profile) == "anthropic":
        yield from _stream_anthropic_once(
            profile, messages, stop_event, logger, prompt, tools=tools
        )
        return
    style = provider_style(profile)
    url = endpoint(profile.get("base_url", ""), style)
    data = payload(profile, messages, prompt, tools=tools)
    saw_content = False
    logger and logger("HTTP", "POST " + url)
    logger and logger("REQUEST", json.dumps(data, ensure_ascii=False, indent=2))
    timeout = httpx.Timeout(float(profile.get("timeout") or 120), connect=20)
    try:
        with httpx.Client(timeout=timeout) as client:
            with client.stream("POST", url, headers=headers(profile), json=data) as response:
                logger and logger("HTTP", f"{response.status_code} {response.reason_phrase}")
                if response.status_code >= 400:
                    body = response.read().decode("utf-8", "replace")
                    logger and logger("HTTP", body)
                    raise ApiError(
                        _friendly_error(response.status_code, body),
                        status=response.status_code,
                    )
                content_type = response.headers.get("content-type", "")
                if "application/json" in content_type:
                    body = response.read().decode("utf-8", "replace")
                    logger and logger("RESPONSE", body)
                    obj = json.loads(body)
                    if obj.get("error"):
                        raise ApiError(str(obj["error"]))
                    choice = (obj.get("choices") or [{}])[0]
                    message = choice.get("message") or {}
                    reasoning = message.get("reasoning_content") or ""
                    content = message.get("content") or ""
                    calls = _normalize_tool_calls(message.get("tool_calls"))
                    if reasoning:
                        saw_content = True
                        yield {"type": "reasoning", "text": reasoning}
                    if content:
                        saw_content = True
                        yield {"type": "content", "text": content}
                    if calls:
                        saw_content = True
                        yield {"type": "tool_calls", "tool_calls": calls}
                    if obj.get("usage"):
                        yield {"type": "usage", "usage": obj["usage"]}
                    if not saw_content:
                        raise ApiError("远端返回了空内容，连接可能被关闭")
                    yield {"type": "done"}
                    return
                # 流式 tool_calls 是按 index 分片下发的，先在旁边攒着，收完再一次性交出去
                pending_calls: dict[int, dict[str, str]] = {}
                for line in response.iter_lines():
                    if stop_event is not None and stop_event.is_set():
                        logger and logger("STREAM", "stopped")
                        break
                    if not line:
                        continue
                    logger and logger("SSE", line)
                    if line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(chunk, dict) and chunk.get("error"):
                        raise ApiError(str(chunk["error"]))
                    if isinstance(chunk, dict) and chunk.get("usage"):
                        yield {"type": "usage", "usage": chunk["usage"]}
                    for choice in (chunk.get("choices") or [] if isinstance(chunk, dict) else []):
                        delta = choice.get("delta") or {}
                        reasoning = delta.get("reasoning_content") or delta.get("reasoning") or ""
                        content = delta.get("content") or ""
                        if reasoning:
                            saw_content = True
                            yield {"type": "reasoning", "text": reasoning}
                        if content:
                            saw_content = True
                            yield {"type": "content", "text": content}
                        for raw_call in delta.get("tool_calls") or []:
                            if not isinstance(raw_call, dict):
                                continue
                            try:
                                index = int(raw_call.get("index") or 0)
                            except (TypeError, ValueError):
                                index = 0
                            slot = pending_calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                            if raw_call.get("id"):
                                slot["id"] = str(raw_call["id"])
                            function = raw_call.get("function") or {}
                            if function.get("name"):
                                slot["name"] += str(function["name"])
                            if function.get("arguments") is not None:
                                arguments = function["arguments"]
                                if not isinstance(arguments, str):
                                    arguments = json.dumps(arguments, ensure_ascii=False)
                                slot["arguments"] += arguments
                if stop_event is not None and stop_event.is_set():
                    yield {"type": "done"}
                    return
                if pending_calls:
                    calls = [
                        {
                            "id": slot["id"] or f"call_{index}",
                            "name": slot["name"],
                            "arguments": slot["arguments"] or "{}",
                        }
                        for index, slot in sorted(pending_calls.items())
                        if slot["name"]
                    ]
                    if calls:
                        saw_content = True
                        yield {"type": "tool_calls", "tool_calls": calls}
                if not saw_content:
                    raise ApiError(
                        "远端关闭了连接，没有返回任何内容（服务端原话可能只在上面的控制台日志里）"
                    )
                yield {"type": "done"}
    except httpx.HTTPError as exc:
        logger and logger("ERROR", f"{type(exc).__name__}: {exc}")
        raise ApiError(f"连接失败（{type(exc).__name__}）：{exc}") from exc
    except ApiError:
        raise
    except Exception as exc:
        logger and logger("ERROR", str(exc))
        raise ApiError(f"请求失败：{exc}") from exc


def list_models(profile: dict[str, Any], logger: Logger | None = None) -> list[str]:
    style = provider_style(profile)
    url = models_endpoint(profile.get("base_url", ""), style)
    timeout = httpx.Timeout(float(profile.get("timeout") or 120), connect=20)
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(url, headers=headers(profile))
            if response.status_code >= 400:
                raise ApiError(
                    _friendly_error(response.status_code, response.text),
                    status=response.status_code,
                )
            data = response.json()
    except httpx.HTTPError as exc:
        raise ApiError(f"连接失败：{exc}") from exc
    items = data.get("data") if isinstance(data, dict) else data
    ids = []
    for item in items or []:
        name = item.get("id") if isinstance(item, dict) else str(item)
        if name and name not in ids:
            ids.append(name)
    if not ids:
        raise ApiError("服务端没有返回模型列表")
    return ids
