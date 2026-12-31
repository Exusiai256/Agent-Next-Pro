"""协议适配测试：Anthropic Messages / xAI / OpenAI 兼容（纯临时 mock，不碰真实数据）。"""

from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pro import api


class _ProtocolHandler(BaseHTTPRequestHandler):
    requests: list[dict] = []
    model_mode: dict[str, str] = {}

    def log_message(self, *_args):
        pass

    def _record(self) -> tuple[str, dict, dict]:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        body = json.loads(raw) if raw else {}
        info = {
            "method": self.command,
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body,
        }
        type(self).requests.append(info)
        return self.path, info["headers"], body

    def _send_json(self, status: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _start_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

    def _sse(self, payload, event: str | None = None) -> None:
        text = ""
        if event:
            text += f"event: {event}\n"
        text += "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"
        self.wfile.write(text.encode("utf-8"))
        self.wfile.flush()

    def _anthropic_stream(self) -> None:
        self._start_sse()
        self._sse(
            {
                "type": "message_start",
                "message": {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "content": [],
                    "model": "claude-test",
                    "usage": {"input_tokens": 11, "output_tokens": 1},
                },
            },
            "message_start",
        )
        self._sse({"type": "ping"}, "ping")
        self._sse(
            {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
            "content_block_start",
        )
        self._sse(
            {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "先想"}},
            "content_block_delta",
        )
        self._sse(
            {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "一下"}},
            "content_block_delta",
        )
        self._sse({"type": "content_block_stop", "index": 0}, "content_block_stop")
        self._sse(
            {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
            "content_block_start",
        )
        self._sse(
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "你"}},
            "content_block_delta",
        )
        self._sse(
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "好"}},
            "content_block_delta",
        )
        self._sse({"type": "content_block_stop", "index": 1}, "content_block_stop")
        self._sse(
            {
                "type": "content_block_start",
                "index": 2,
                "content_block": {"type": "tool_use", "id": "toolu_1", "name": "list_dir", "input": {}},
            },
            "content_block_start",
        )
        self._sse(
            {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"pa'}},
            "content_block_delta",
        )
        self._sse(
            {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": 'th": "."}'}},
            "content_block_delta",
        )
        self._sse({"type": "content_block_stop", "index": 2}, "content_block_stop")
        self._sse(
            {
                "type": "message_delta",
                "delta": {"stop_reason": "tool_use"},
                "usage": {"output_tokens": 7},
            },
            "message_delta",
        )
        self._sse({"type": "message_stop"}, "message_stop")

    def do_GET(self):
        path, headers, _body = self._record()
        if path.startswith("/v1/models") or path == "/models":
            if headers.get("x-api-key") == "bad-key":
                self._send_json(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
                return
            self._send_json(
                200,
                {
                    "data": [
                        {"id": "claude-sonnet-4-5", "type": "model"},
                        {"id": "claude-haiku-4-5", "type": "model"},
                        {"id": "claude-sonnet-4-5", "type": "model"},
                    ],
                    "has_more": False,
                },
            )
            return
        if path == "/xai/v1/models":
            self._send_json(200, {"data": [{"id": "grok-4"}, {"id": "grok-4-mini"}]})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self):
        path, headers, body = self._record()
        model = str(body.get("model") or "")
        if path == "/v1/messages":
            if headers.get("x-api-key") == "bad-key":
                self._send_json(
                    401,
                    {
                        "type": "error",
                        "error": {
                            "type": "authentication_error",
                            "message": "invalid x-api-key: please check your key",
                        },
                    },
                )
                return
            if model == "claude-json":
                self._send_json(
                    200,
                    {
                        "id": "msg_json",
                        "type": "message",
                        "role": "assistant",
                        "model": model,
                        "content": [
                            {"type": "thinking", "thinking": "思考中"},
                            {"type": "text", "text": "好的，我来查。"},
                            {"type": "tool_use", "id": "toolu_json", "name": "read_file", "input": {"path": "a.txt"}},
                        ],
                        "stop_reason": "tool_use",
                        "usage": {"input_tokens": 20, "output_tokens": 9},
                    },
                )
                return
            if model == "claude-empty":
                self._send_json(200, {"content": [], "usage": {"input_tokens": 3, "output_tokens": 0}})
                return
            self._anthropic_stream()
            return
        if path == "/xai/v1/chat/completions" or path == "/openai/v1/chat/completions":
            self._start_sse()
            chunks = [
                {"choices": [{"delta": {"reasoning_content": "想"}}]},
                {"choices": [{"delta": {"content": "嗨"}}]},
                {"choices": [{"delta": {"content": "，xAI"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}},
            ]
            for chunk in chunks:
                self.wfile.write(("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        self._send_json(404, {"error": "unknown path " + path})


class ProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _ProtocolHandler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.root = "http://127.0.0.1:%s" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _ProtocolHandler.requests = []

    def profile(self, **overrides):
        profile = {
            "base_url": self.root,
            "api_key": "sk-ant-test",
            "model": "claude-test",
            "api_style": "anthropic",
            "max_tokens": 256,
            "temperature": 0.3,
            "top_p": 0.9,
            "reasoning_effort": "high",
            "stream": 1,
            "timeout": 10,
        }
        profile.update(overrides)
        return profile

    # ---------- 端点 / 头 / helper ----------
    def test_provider_style(self):
        self.assertEqual(api.provider_style({"api_style": "anthropic"}), "anthropic")
        self.assertEqual(api.provider_style({"api_style": "xai"}), "xai")
        self.assertEqual(api.provider_style({"api_style": "openai"}), "openai")
        self.assertEqual(api.provider_style({"api_style": "weird"}), "openai")
        self.assertEqual(api.provider_style({"api_style": ""}), "openai")
        self.assertEqual(api.provider_style({}), "openai")
        self.assertEqual(api.provider_style(None), "openai")

    def test_endpoints(self):
        # anthropic
        self.assertEqual(api.endpoint("https://api.anthropic.com", "anthropic"), "https://api.anthropic.com/v1/messages")
        self.assertEqual(api.endpoint("https://api.anthropic.com/", "anthropic"), "https://api.anthropic.com/v1/messages")
        self.assertEqual(api.endpoint("https://api.anthropic.com/v1", "anthropic"), "https://api.anthropic.com/v1/messages")
        self.assertEqual(api.endpoint("https://api.anthropic.com/v1/messages", "anthropic"), "https://api.anthropic.com/v1/messages")
        self.assertEqual(api.models_endpoint("https://api.anthropic.com", "anthropic"), "https://api.anthropic.com/v1/models")
        self.assertEqual(api.models_endpoint("https://api.anthropic.com/v1", "anthropic"), "https://api.anthropic.com/v1/models")
        self.assertEqual(api.models_endpoint("https://api.anthropic.com/v1/messages", "anthropic"), "https://api.anthropic.com/v1/models")
        # xai
        self.assertEqual(api.endpoint("https://api.x.ai", "xai"), "https://api.x.ai/v1/chat/completions")
        self.assertEqual(api.endpoint("https://api.x.ai/", "xai"), "https://api.x.ai/v1/chat/completions")
        self.assertEqual(api.endpoint("https://api.x.ai/v1", "xai"), "https://api.x.ai/v1/chat/completions")
        self.assertEqual(api.endpoint("https://api.x.ai/v1/chat/completions", "xai"), "https://api.x.ai/v1/chat/completions")
        self.assertEqual(api.endpoint("https://proxy.example.com/custom/xai", "xai"), "https://proxy.example.com/custom/xai/chat/completions")
        self.assertEqual(api.models_endpoint("https://api.x.ai", "xai"), "https://api.x.ai/v1/models")
        self.assertEqual(api.models_endpoint("https://api.x.ai/v1", "xai"), "https://api.x.ai/v1/models")
        self.assertEqual(api.models_endpoint("https://proxy.example.com/custom/xai", "xai"), "https://proxy.example.com/custom/xai/models")
        # openai 兼容旧签名
        self.assertEqual(api.endpoint("https://api.openai.com/v1"), "https://api.openai.com/v1/chat/completions")
        self.assertEqual(api.endpoint("https://api.openai.com/v1/chat/completions"), "https://api.openai.com/v1/chat/completions")
        self.assertEqual(api.models_endpoint("https://api.openai.com/v1"), "https://api.openai.com/v1/models")
        self.assertEqual(api.endpoint("https://api.x.ai", "openai"), "https://api.x.ai/chat/completions")
        with self.assertRaises(api.ApiError):
            api.endpoint("  ", "anthropic")

    def test_headers(self):
        anthropic = api.headers({"api_key": "sk-ant", "api_style": "anthropic"})
        self.assertEqual(anthropic["x-api-key"], "sk-ant")
        self.assertEqual(anthropic["anthropic-version"], "2023-06-01")
        self.assertEqual(anthropic["Content-Type"], "application/json")
        self.assertIn("Accept", anthropic)
        self.assertNotIn("Authorization", anthropic)
        for style in ("openai", "xai", "unknown"):
            wire = api.headers({"api_key": "sk-x", "api_style": style})
            self.assertEqual(wire["Authorization"], "Bearer sk-x")
            self.assertNotIn("x-api-key", wire)
            self.assertNotIn("anthropic-version", wire)

    # ---------- payload / api_messages ----------
    def test_anthropic_payload_tools_and_system(self):
        messages = [
            {"role": "system", "content": "历史里的系统提示"},
            {"role": "user", "content": "写个文件"},
            {
                "role": "assistant",
                "content": "先看看目录",
                "tool_calls": [{"id": "toolu_1", "name": "list_dir", "arguments": '{"path": "."}'}],
            },
            {"role": "tool", "tool_call_id": "toolu_1", "tool_name": "list_dir", "content": "a.txt\nb.txt"},
            {"role": "tool", "tool_call_id": "toolu_2", "tool_name": "read_file", "content": ""},
            {"role": "assistant", "content": "好了"},
        ]
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "list_dir",
                    "description": "列目录",
                    "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
                },
            },
            {
                "type": "function",
                "function": {"name": "NoArgs", "description": "", "parameters": {"type": "object", "properties": {}}},
            },
        ]
        # prompt 显式给出时覆盖 profile.system_prompt（与 OpenAI 路径一致）
        profile = self.profile(system_prompt="profile 系统提示")
        built = api.payload(profile, messages, prompt="会话提示", tools=tools)
        from_profile = api.payload(profile, [{"role": "user", "content": "hi"}])
        self.assertEqual(from_profile["system"], "profile 系统提示")
        self.assertEqual(built["model"], "claude-test")
        self.assertEqual(built["max_tokens"], 256)
        self.assertEqual(built["temperature"], 0.3)
        self.assertEqual(built["top_p"], 0.9)
        self.assertIs(built["stream"], True)
        self.assertEqual(built["system"], "会话提示\n\n历史里的系统提示")
        self.assertIn("历史里的系统提示", built["system"])
        self.assertEqual([m["role"] for m in built["messages"]], ["user", "assistant", "user", "assistant"])
        user1, assistant1, user2, assistant2 = built["messages"]
        self.assertEqual(user1["content"], [{"type": "text", "text": "写个文件"}])
        self.assertEqual(assistant1["content"][0], {"type": "text", "text": "先看看目录"})
        self.assertEqual(
            assistant1["content"][1],
            {"type": "tool_use", "id": "toolu_1", "name": "list_dir", "input": {"path": "."}},
        )
        # 连续 tool_result 合并进同一条 user 消息，空输出补占位
        self.assertEqual(len(user2["content"]), 2)
        self.assertEqual(
            user2["content"][0],
            {"type": "tool_result", "tool_use_id": "toolu_1", "content": "a.txt\nb.txt"},
        )
        self.assertEqual(
            user2["content"][1],
            {"type": "tool_result", "tool_use_id": "toolu_2", "content": "（无输出）"},
        )
        self.assertEqual(assistant2["content"], [{"type": "text", "text": "好了"}])
        # tools → input_schema；reasoning_effort / enable_thinking 不下发
        self.assertEqual(
            built["tools"][0],
            {
                "name": "list_dir",
                "description": "列目录",
                "input_schema": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
            },
        )
        self.assertEqual(built["tools"][1]["name"], "NoArgs")
        self.assertEqual(built["tools"][1]["input_schema"], {"type": "object", "properties": {}})
        self.assertEqual(built["tool_choice"], {"type": "auto"})
        self.assertNotIn("reasoning_effort", built)
        self.assertNotIn("enable_thinking", built)
        # api_messages 旧签名在 anthropic 下同样兼容
        wire = api.api_messages(profile, messages, "会话提示")
        self.assertEqual(wire["messages"], built["messages"])
        self.assertIn("会话提示", wire["system"])

    def test_anthropic_plain_conversation_merges_same_role(self):
        profile = self.profile(api_style="anthropic", system_prompt="系统")
        built = api.payload(
            profile,
            [
                {"role": "user", "content": "第一句"},
                {"role": "user", "content": "第二句"},
                {"role": "assistant", "content": "答"},
                {"role": "assistant", "content": "补充"},
            ],
        )
        self.assertEqual(built["system"], "系统")
        self.assertEqual([m["role"] for m in built["messages"]], ["user", "assistant"])
        self.assertEqual(
            built["messages"][0]["content"],
            [{"type": "text", "text": "第一句"}, {"type": "text", "text": "第二句"}],
        )
        self.assertEqual(
            built["messages"][1]["content"],
            [{"type": "text", "text": "答"}, {"type": "text", "text": "补充"}],
        )
        self.assertNotIn("tools", built)
        # 小写/别名归一化
        self.assertEqual(api.provider_style({"api_style": "Claude"}), "anthropic")

    def test_anthropic_image_and_text_attachment(self):
        profile = self.profile(api_style="anthropic")
        messages = [
            {
                "role": "user",
                "content": "看图",
                "attachments": [
                    {"kind": "image", "name": "a.png", "data_url": "data:image/png;base64,AAAA"},
                    {"kind": "text", "name": "note.txt", "text": "备注内容"},
                    {"kind": "binary", "name": "blob.bin", "mime": "application/octet-stream", "size": 4, "data_url": "data:application/octet-stream;base64,BBBB"},
                ],
            }
        ]
        built = api.payload(profile, messages)
        blocks = built["messages"][0]["content"]
        self.assertEqual(blocks[0]["type"], "text")
        self.assertIn("看图", blocks[0]["text"])
        self.assertIn("--- 文件：note.txt ---", blocks[0]["text"])
        self.assertIn("备注内容", blocks[0]["text"])
        self.assertIn("blob.bin", blocks[0]["text"])
        self.assertEqual(
            blocks[1],
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"},
            },
        )
        # 仅图片没有文字时不应产生空 text block
        only_image = api.payload(
            profile,
            [{"role": "user", "content": "", "attachments": [{"kind": "image", "data_url": "data:image/jpeg;base64,CCCC"}]}],
        )
        self.assertEqual(
            only_image["messages"][0]["content"],
            [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "CCCC"}}],
        )

    # ---------- 流式 ----------
    def test_anthropic_streaming(self):
        profile = self.profile(api_style="anthropic", system_prompt="sys")
        messages = [
            {"role": "user", "content": "看看目录"},
        ]
        tools = [
            {
                "type": "function",
                "function": {"name": "list_dir", "description": "列目录", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}},
            }
        ]
        events = list(api.stream_chat(profile, messages, tools=tools))
        req = _ProtocolHandler.requests[-1]
        self.assertEqual(req["method"], "POST")
        self.assertEqual(req["path"], "/v1/messages")
        self.assertEqual(req["headers"]["x-api-key"], "sk-ant-test")
        self.assertEqual(req["headers"]["anthropic-version"], "2023-06-01")
        self.assertEqual(req["headers"]["content-type"], "application/json")
        self.assertNotIn("authorization", req["headers"])
        body = req["body"]
        self.assertEqual(body["model"], "claude-test")
        self.assertEqual(body["max_tokens"], 256)
        self.assertEqual(body["system"], "sys")
        self.assertEqual(body["messages"], [{"role": "user", "content": [{"type": "text", "text": "看看目录"}]}])
        self.assertEqual(body["tools"][0]["input_schema"]["properties"]["path"]["type"], "string")
        self.assertNotIn("reasoning_effort", body)
        self.assertNotIn("enable_thinking", body)
        self.assertNotIn("send_thinking_off", body)

        types = [e["type"] for e in events]
        # tool_calls 在流结束时统一汇总；usage 可能在 message_delta 时先于 tool_calls 到达（与 OpenAI 路径一致）。
        self.assertEqual(
            [t for t in types if t != "usage"],
            ["reasoning", "reasoning", "content", "content", "tool_calls", "done"],
        )
        self.assertEqual(types.count("usage"), 1)
        self.assertEqual(types[-1], "done")
        self.assertEqual("".join(e["text"] for e in events if e["type"] == "reasoning"), "先想一下")
        self.assertEqual("".join(e["text"] for e in events if e["type"] == "content"), "你好")
        calls = [e for e in events if e["type"] == "tool_calls"][0]["tool_calls"]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["id"], "toolu_1")
        self.assertEqual(calls[0]["name"], "list_dir")
        self.assertEqual(json.loads(calls[0]["arguments"]), {"path": "."})
        usage = [e for e in events if e["type"] == "usage"][-1]["usage"]
        self.assertEqual(usage, {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18})
        self.assertEqual(events[-1], {"type": "done"})

    def test_anthropic_nonstream(self):
        profile = self.profile(api_style="anthropic", model="claude-json", stream=0)
        events = list(api.stream_chat(profile, [{"role": "user", "content": "读文件"}]))
        req = _ProtocolHandler.requests[-1]
        self.assertFalse(req["body"]["stream"])
        self.assertEqual([e["type"] for e in events], ["reasoning", "content", "tool_calls", "usage", "done"])
        self.assertEqual(events[0]["text"], "思考中")
        self.assertEqual(events[1]["text"], "好的，我来查。")
        self.assertEqual(
            events[2]["tool_calls"],
            [{"id": "toolu_json", "name": "read_file", "arguments": '{"path": "a.txt"}'}],
        )
        self.assertEqual(events[3]["usage"], {"prompt_tokens": 20, "completion_tokens": 9, "total_tokens": 29})

    def test_anthropic_empty_stream_and_empty_json(self):
        profile = self.profile(api_style="anthropic", model="claude-empty", stream=0)
        with self.assertRaises(api.ApiError) as ctx:
            list(api.stream_chat(profile, [{"role": "user", "content": "hi"}]))
        self.assertIn("空内容", str(ctx.exception))

    # ---------- 错误 / 模型列表 ----------
    def test_anthropic_401_error_keeps_server_message(self):
        profile = self.profile(api_style="anthropic", api_key="bad-key")
        with self.assertRaises(api.ApiError) as ctx:
            list(api.stream_chat(profile, [{"role": "user", "content": "hi"}]))
        self.assertEqual(ctx.exception.status, 401)
        self.assertIn("invalid x-api-key: please check your key", str(ctx.exception))
        self.assertEqual(_ProtocolHandler.requests[-1]["path"], "/v1/messages")

    def test_anthropic_error_without_fallback(self):
        profile = self.profile(api_style="anthropic", api_key="bad-key", reasoning_effort="high", send_thinking_off=1)
        with self.assertRaises(api.ApiError) as ctx:
            list(api.stream_chat(profile, [{"role": "user", "content": "hi"}]))
        self.assertEqual(ctx.exception.status, 401)
        # 只请求一次：Anthropic 不触发“去掉 thinking 再试”
        self.assertEqual(len([r for r in _ProtocolHandler.requests if r["path"] == "/v1/messages"]), 1)

    def test_anthropic_list_models(self):
        profile = self.profile(api_style="anthropic")
        ids = api.list_models(profile)
        req = _ProtocolHandler.requests[-1]
        self.assertEqual(req["method"], "GET")
        self.assertEqual(req["path"], "/v1/models")
        self.assertEqual(req["headers"]["x-api-key"], "sk-ant-test")
        self.assertEqual(req["headers"]["anthropic-version"], "2023-06-01")
        self.assertEqual(ids, ["claude-sonnet-4-5", "claude-haiku-4-5"])
        with self.assertRaises(api.ApiError) as ctx:
            api.list_models(self.profile(api_style="anthropic", api_key="bad-key"))
        self.assertEqual(ctx.exception.status, 401)
        self.assertIn("invalid x-api-key", str(ctx.exception))

    # ---------- xAI ----------
    def test_xai_streaming_and_headers(self):
        profile = self.profile(api_style="xai", base_url=self.root + "/xai/v1", api_key="xai-key", model="grok-4", reasoning_effort="high")
        events = list(api.stream_chat(profile, [{"role": "user", "content": "hi"}]))
        req = _ProtocolHandler.requests[-1]
        self.assertEqual(req["path"], "/xai/v1/chat/completions")
        self.assertEqual(req["headers"]["authorization"], "Bearer xai-key")
        self.assertNotIn("x-api-key", req["headers"])
        self.assertEqual(req["body"]["reasoning_effort"], "high")
        self.assertEqual(req["body"]["messages"], [{"role": "user", "content": "hi"}])
        self.assertEqual("".join(e["text"] for e in events if e["type"] == "reasoning"), "想")
        self.assertEqual("".join(e["text"] for e in events if e["type"] == "content"), "嗨，xAI")
        self.assertEqual([e["type"] for e in events][-1], "done")
        usage = [e for e in events if e["type"] == "usage"][-1]["usage"]
        self.assertEqual(usage["total_tokens"], 8)
        # xAI 的 list_models 仍走 OpenAI 风格
        self.assertEqual(api.list_models(profile), ["grok-4", "grok-4-mini"])
        self.assertEqual(_ProtocolHandler.requests[-1]["path"], "/xai/v1/models")

    # ---------- OpenAI 回归 ----------
    def test_openai_regression(self):
        profile = self.profile(api_style="unknown", base_url=self.root + "/openai/v1", api_key="oa-key", model="gpt-test", reasoning_effort="off")
        self.assertEqual(api.endpoint(profile["base_url"]), self.root + "/openai/v1/chat/completions")
        built = api.payload(profile, [{"role": "user", "content": "hi"}])
        self.assertEqual(built["messages"], [{"role": "user", "content": "hi"}])
        self.assertNotIn("reasoning_effort", built)
        events = list(api.stream_chat(profile, [{"role": "user", "content": "hi"}]))
        req = _ProtocolHandler.requests[-1]
        self.assertEqual(req["path"], "/openai/v1/chat/completions")
        self.assertEqual(req["headers"]["authorization"], "Bearer oa-key")
        self.assertEqual("".join(e["text"] for e in events if e["type"] == "reasoning"), "想")
        self.assertEqual("".join(e["text"] for e in events if e["type"] == "content"), "嗨，xAI")
        self.assertEqual(events[-1], {"type": "done"})

    def test_openai_payload_attachments_and_tools_unchanged(self):
        profile = {"system_prompt": "系统", "model": "m", "max_tokens": 128, "temperature": 0.2, "top_p": 0.9, "reasoning_effort": "high", "stream": 1}
        messages = [
            {"role": "user", "content": "看图", "attachments": [{"kind": "image", "data_url": "data:image/png;base64,AAAA"}]},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "call_1", "name": "list_dir", "arguments": '{"path": "."}'}]},
            {"role": "tool", "tool_call_id": "call_1", "tool_name": "list_dir", "content": "a.txt"},
            {"role": "assistant", "content": "好了"},
        ]
        built = api.payload(profile, messages)
        self.assertEqual(built["messages"][0], {"role": "system", "content": "系统"})
        self.assertEqual(built["messages"][1]["content"][1]["type"], "image_url")
        self.assertEqual(built["messages"][2]["tool_calls"][0]["function"]["name"], "list_dir")
        self.assertEqual(built["messages"][3]["role"], "tool")
        self.assertEqual(built["messages"][3]["tool_call_id"], "call_1")
        self.assertEqual(built["reasoning_effort"], "high")
        tools = [{"type": "function", "function": {"name": "list_dir", "description": "d", "parameters": {"type": "object"}}}]
        with_tools = api.payload(profile, [{"role": "user", "content": "hi"}], tools=tools)
        self.assertEqual(with_tools["tools"], tools)
        self.assertEqual(with_tools["tool_choice"], "auto")


if __name__ == "__main__":
    unittest.main()
