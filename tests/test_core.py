from __future__ import annotations

import json
import shutil
import sys
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pro import api, harness, secrets, transcript
from pro import envcheck, tavern
from pro.db import Database
from pro.ui.editor import parse_blocks, serialize_blocks
from pro.ui.tools import run_tool


class _RetryHandler(BaseHTTPRequestHandler):
    calls = []
    flaky_attempts = 0

    def log_message(self, *_args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).calls.append(payload.get("model"))
        model = payload.get("model")
        if model == "bad-model":
            body = b'{"error": {"message": "invalid api key"}}'
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if model == "flaky-model":
            type(self).flaky_attempts += 1
            if type(self).flaky_attempts == 1:
                body = b'{"error": {"message": "upstream hiccup"}}'
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
        if model == "midstream-model":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            chunk = {"choices": [{"delta": {"content": "半截"}}]}
            self.wfile.write(
                ("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode("utf-8")
            )
            self.wfile.flush()
            self.close_connection = True
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "先想"}}]},
            {"choices": [{"delta": {"reasoning_content": "一下"}}]},
            {"choices": [{"delta": {"content": "你"}}]},
            {"choices": [{"delta": {"content": "好"}}]},
        ]
        for chunk in chunks:
            self.wfile.write(
                ("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode("utf-8")
            )
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


class StreamRetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _RetryHandler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base_url = "http://127.0.0.1:%s/v1" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _RetryHandler.calls = []
        _RetryHandler.flaky_attempts = 0

    def profile(self, **overrides):
        profile = {
            "base_url": self.base_url,
            "api_key": "sk-test",
            "model": "mock-model",
            "max_tokens": 128,
            "temperature": 0.2,
            "reasoning_effort": "off",
            "timeout": 10,
        }
        profile.update(overrides)
        return profile

    def test_reasoning_kept_even_when_off(self):
        events = list(api.stream_chat(self.profile(), [{"role": "user", "content": "hi"}]))
        reasoning = "".join(e["text"] for e in events if e["type"] == "reasoning")
        content = "".join(e["text"] for e in events if e["type"] == "content")
        self.assertEqual(reasoning, "先想一下")
        self.assertEqual(content, "你好")

    def test_auto_retry_after_500(self):
        events = list(
            api.stream_chat(
                self.profile(model="flaky-model"),
                [{"role": "user", "content": "hi"}],
                retry={"enabled": True, "count": 2, "delay": 0},
            )
        )
        self.assertIn("retry", [e["type"] for e in events])
        self.assertEqual(_RetryHandler.flaky_attempts, 2)
        content = "".join(e["text"] for e in events if e["type"] == "content")
        self.assertEqual(content, "你好")

    def test_auto_retry_disabled(self):
        with self.assertRaises(api.ApiError) as caught:
            list(
                api.stream_chat(
                    self.profile(model="flaky-model"),
                    [{"role": "user", "content": "hi"}],
                    retry={"enabled": False, "count": 2, "delay": 0},
                )
            )
        self.assertEqual(caught.exception.status, 500)
        self.assertEqual(_RetryHandler.flaky_attempts, 1)

    def test_no_retry_after_content(self):
        events = list(
            api.stream_chat(
                self.profile(model="midstream-model"),
                [{"role": "user", "content": "hi"}],
                retry={"enabled": True, "count": 2, "delay": 0},
            )
        )
        self.assertNotIn("retry", [e["type"] for e in events])
        self.assertEqual(_RetryHandler.calls, ["midstream-model"])

    def test_non_retryable_status_is_not_retried(self):
        with self.assertRaises(api.ApiError) as caught:
            list(
                api.stream_chat(
                    self.profile(model="bad-model"),
                    [{"role": "user", "content": "hi"}],
                    retry={"enabled": True, "count": 2, "delay": 0},
                )
            )
        self.assertEqual(caught.exception.status, 401)
        self.assertEqual(len(_RetryHandler.calls), 1)


class _HarnessHandler(BaseHTTPRequestHandler):
    requests = []
    nonstream = False

    def log_message(self, *_args):
        pass

    def _sse(self, chunks):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(
                ("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode("utf-8")
            )
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).requests.append(payload)
        model = payload.get("model")
        messages = payload.get("messages") or []
        has_tool_result = any(m.get("role") == "tool" for m in messages)
        if type(self).nonstream:
            if not has_tool_result:
                message = {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_ns",
                            "type": "function",
                            "function": {
                                "name": "write_file",
                                "arguments": json.dumps(
                                    {"path": "ns.txt", "content": "非流式"}, ensure_ascii=False
                                ),
                            },
                        }
                    ],
                }
            else:
                message = {"role": "assistant", "content": "非流式搞定"}
            body = json.dumps(
                {"choices": [{"message": message, "finish_reason": "stop"}]},
                ensure_ascii=False,
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if model == "loop-model":
            call = {
                "index": 0,
                "id": "call_loop",
                "type": "function",
                "function": {"name": "list_dir", "arguments": "{}"},
            }
            self._sse([{"choices": [{"delta": {"tool_calls": [call]}}]}])
            return
        if has_tool_result:
            if model == "admin-model":
                final = "管理员权限不足，没法继续"
            else:
                final = "搞定"
            self._sse(
                [
                    {"choices": [{"delta": {"reasoning_content": "看看结果"}}]},
                    {"choices": [{"delta": {"content": final[:2]}}]},
                    {"choices": [{"delta": {"content": final[2:]}}]},
                ]
            )
            return
        if model == "admin-model":
            call = {
                "index": 0,
                "id": "call_admin",
                "type": "function",
                "function": {
                    "name": "run_shell",
                    "arguments": json.dumps({"command": "net user foo bar /add"}),
                },
            }
            self._sse([{"choices": [{"delta": {"tool_calls": [call]}}]}])
            return
        # tool-model：一轮里调用两个工具，参数按分片下发，验证拼接
        first = {
            "index": 0,
            "id": "call_write",
            "type": "function",
            "function": {"name": "write_file", "arguments": '{"path": "hello.txt", '},
        }
        first_more = {
            "index": 0,
            "function": {
                "arguments": '"content": ' + json.dumps("HARNESS 写入成功", ensure_ascii=False) + "}"
            },
        }
        second = {
            "index": 1,
            "id": "call_list",
            "type": "function",
            "function": {"name": "list_dir", "arguments": '{"path": "."}'},
        }
        self._sse(
            [
                {"choices": [{"delta": {"reasoning_content": "先写个文件"}}]},
                {"choices": [{"delta": {"tool_calls": [first]}}]},
                {"choices": [{"delta": {"tool_calls": [first_more]}}]},
                {"choices": [{"delta": {"tool_calls": [second]}}]},
            ]
        )


class HarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _HarnessHandler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base_url = "http://127.0.0.1:%s/v1" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _HarnessHandler.requests = []
        _HarnessHandler.nonstream = False
        self.tmp = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def profile(self, **overrides):
        profile = {
            "base_url": self.base_url,
            "api_key": "sk-test",
            "model": "tool-model",
            "max_tokens": 256,
            "temperature": 0.2,
            "reasoning_effort": "off",
            "timeout": 10,
        }
        profile.update(overrides)
        return profile

    def test_tool_loop_writes_file_and_lists_dir(self):
        events = list(
            harness.run_agent(
                self.profile(),
                [{"role": "user", "content": "写个文件"}],
                workspace=self.tmp,
            )
        )
        kinds = [e["type"] for e in events]
        self.assertIn("tool_start", kinds)
        self.assertIn("tool_result", kinds)
        final_assistant = [
            e for e in events if e["type"] == "assistant" and e.get("final")
        ]
        self.assertEqual(len(final_assistant), 1)
        self.assertEqual(final_assistant[0]["message"]["content"], "搞定")
        first_assistant = [e for e in events if e["type"] == "assistant"][0]
        self.assertEqual(
            [c["name"] for c in first_assistant["message"]["tool_calls"]],
            ["write_file", "list_dir"],
        )
        self.assertEqual((self.tmp / "hello.txt").read_text(encoding="utf-8"), "HARNESS 写入成功")
        results = [e for e in events if e["type"] == "tool_result"]
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r["ok"] for r in results))
        self.assertIn("hello.txt", results[1]["content"])
        # 请求侧：带 tools，第二轮带上了 assistant tool_calls 和 tool 结果
        self.assertEqual(len(_HarnessHandler.requests), 2)
        first_req, second_req = _HarnessHandler.requests
        self.assertTrue(first_req.get("tools"))
        self.assertEqual(first_req.get("tool_choice"), "auto")
        wire = second_req["messages"]
        assistant_wire = [m for m in wire if m.get("role") == "assistant"][0]
        self.assertEqual(assistant_wire["tool_calls"][0]["id"], "call_write")
        self.assertEqual(
            json.loads(assistant_wire["tool_calls"][0]["function"]["arguments"])["path"],
            "hello.txt",
        )
        tool_wire = [m for m in wire if m.get("role") == "tool"]
        self.assertEqual([m["tool_call_id"] for m in tool_wire], ["call_write", "call_list"])
        self.assertEqual(events[-1]["type"], "done")

    def test_admin_command_is_blocked_with_fixed_message(self):
        events = list(
            harness.run_agent(
                self.profile(model="admin-model"),
                [{"role": "user", "content": "加个账户"}],
                workspace=self.tmp,
                admin_fn=lambda: False,
            )
        )
        admin_events = [e for e in events if e["type"] == "admin_required"]
        self.assertEqual(len(admin_events), 1)
        self.assertEqual(admin_events[0]["message"], harness.ADMIN_MESSAGE)
        self.assertEqual(harness.ADMIN_MESSAGE, "该功能需要管理员权限，请使用管理员权限打开.bat文件")
        results = [e for e in events if e["type"] == "tool_result"]
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["admin_required"])
        self.assertFalse(results[0]["ok"])
        self.assertIn("未执行", results[0]["content"])
        self.assertIn(harness.ADMIN_MESSAGE, results[0]["content"])
        # 被拦下的命令没有真去执行：第二轮请求的 tool 结果里是拦截说明
        tool_wire = [m for m in _HarnessHandler.requests[1]["messages"] if m["role"] == "tool"]
        self.assertIn("未执行", tool_wire[0]["content"])

    def test_admin_precheck_rules(self):
        self.assertIsNotNone(harness.admin_shell_reason("net user foo bar /add"))
        self.assertIsNotNone(harness.admin_shell_reason("reg add HKLM\\Software\\X /v a /d b"))
        self.assertIsNotNone(harness.admin_shell_reason("Set-ExecutionPolicy RemoteSigned"))
        self.assertIsNone(harness.admin_shell_reason("Set-ExecutionPolicy RemoteSigned -Scope CurrentUser"))
        self.assertIsNone(harness.admin_shell_reason("Get-ChildItem"))
        self.assertIsNone(harness.admin_shell_reason("echo hi > out.txt"))
        if sys.platform == "win32":
            self.assertIsNotNone(harness.protected_path_reason(Path(r"C:\Windows\System32\drivers\etc\hosts")))
            self.assertIsNone(harness.protected_path_reason(self.tmp / "a.txt"))
        self.assertTrue(harness.looks_like_admin_error("Access is denied."))
        self.assertTrue(harness.looks_like_admin_error("请求的操作需要提升。"))
        self.assertFalse(harness.looks_like_admin_error("普通报错"))

    def test_approver_can_deny(self):
        events = list(
            harness.run_agent(
                self.profile(),
                [{"role": "user", "content": "写个文件"}],
                workspace=self.tmp,
                approver=lambda name, args: False,
            )
        )
        results = [e for e in events if e["type"] == "tool_result"]
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r["blocked"] for r in results))
        self.assertIn("用户拒绝", results[0]["content"])
        self.assertFalse((self.tmp / "hello.txt").exists())

    def test_max_rounds_stops(self):
        events = list(
            harness.run_agent(
                self.profile(model="loop-model"),
                [{"role": "user", "content": "一直调工具"}],
                workspace=self.tmp,
                max_rounds=2,
            )
        )
        self.assertEqual(len(_HarnessHandler.requests), 2)
        notice = [e for e in events if e["type"] == "assistant"][-1]["message"]["content"]
        self.assertIn("最大轮数 2", notice)
        self.assertEqual(events[-1]["type"], "done")

    def test_nonstream_tool_calls(self):
        _HarnessHandler.nonstream = True
        events = list(
            harness.run_agent(
                self.profile(),
                [{"role": "user", "content": "写个文件"}],
                workspace=self.tmp,
            )
        )
        self.assertTrue((self.tmp / "ns.txt").exists())
        self.assertEqual((self.tmp / "ns.txt").read_text(encoding="utf-8"), "非流式")
        final = [e for e in events if e["type"] == "assistant" and e.get("final")][0]
        self.assertEqual(final["message"]["content"], "非流式搞定")

    def test_run_shell_real_command(self):
        if sys.platform != "win32":
            self.skipTest("PowerShell only on Windows")
        result = harness.execute_tool(
            "run_shell", {"command": "Write-Output 'hello-from-harness'"}, self.tmp
        )
        self.assertTrue(result["ok"])
        self.assertIn("hello-from-harness", result["content"])
        self.assertIn("退出码：0", result["content"])

    def test_read_file_and_write_append(self):
        (self.tmp / "note.txt").write_text("第一行\n第二行\n第三行\n", encoding="utf-8")
        read = harness.execute_tool("read_file", {"path": "note.txt", "offset": 2, "limit": 1}, self.tmp)
        self.assertTrue(read["ok"])
        self.assertIn("第二行", read["content"])
        self.assertNotIn("第一行", read["content"])
        self.assertNotIn("第三行", read["content"])
        written = harness.execute_tool(
            "write_file", {"path": "sub/dir/a.txt", "content": "A"}, self.tmp
        )
        self.assertTrue(written["ok"])
        appended = harness.execute_tool(
            "write_file", {"path": "sub/dir/a.txt", "content": "B", "mode": "append"}, self.tmp
        )
        self.assertTrue(appended["ok"])
        self.assertEqual((self.tmp / "sub/dir/a.txt").read_text(encoding="utf-8"), "AB")

    def test_api_tool_protocol(self):
        messages = [
            {"role": "user", "content": "写个文件"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"id": "call_1", "name": "list_dir", "arguments": '{"path": "."}'}
                ],
            },
            {"role": "tool", "tool_call_id": "call_1", "tool_name": "list_dir", "content": "a.txt"},
            {"role": "assistant", "content": "好了"},
        ]
        wire = api.api_messages({"system_prompt": "sys"}, messages)
        self.assertEqual([m["role"] for m in wire], ["system", "user", "assistant", "tool", "assistant"])
        self.assertEqual(wire[2]["tool_calls"][0]["function"]["name"], "list_dir")
        self.assertEqual(wire[3]["tool_call_id"], "call_1")
        self.assertEqual(wire[3]["content"], "a.txt")
        plain = api.api_messages({"system_prompt": "sys"}, [{"role": "user", "content": "hi"}])
        self.assertEqual(plain[-1], {"role": "user", "content": "hi"})
        self.assertNotIn("tools", api.payload({}, [{"role": "user", "content": "hi"}]))
        body = api.payload({}, [{"role": "user", "content": "hi"}], tools=harness.TOOLS)
        self.assertEqual(body["tool_choice"], "auto")
        self.assertEqual(len(body["tools"]), len(harness.TOOLS))

    def test_db_round_trip_tool_fields(self):
        db = Database(self.tmp / "harness.db")
        try:
            profile_id = db.save_profile({"name": "h", "base_url": "https://example.com/v1", "model": "m"})
            session_id = db.create_session("工具", profile_id)
            db.add_message(session_id, "user", "跑一下")
            db.add_message(
                session_id,
                "assistant",
                "",
                reasoning="想",
                tool_calls=[{"id": "c1", "name": "list_dir", "arguments": "{}"}],
            )
            db.add_message(session_id, "tool", "结果", tool_call_id="c1", tool_name="list_dir")
            db.add_message(session_id, "assistant", "完成")
            rows = db.messages(session_id)
            self.assertEqual([r["role"] for r in rows], ["user", "assistant", "tool", "assistant"])
            self.assertEqual(rows[1]["tool_calls"][0]["name"], "list_dir")
            self.assertEqual(rows[2]["tool_call_id"], "c1")
            self.assertEqual(rows[2]["tool_name"], "list_dir")
            self.assertEqual(rows[0]["tool_calls"], [])
        finally:
            db.close()

    def test_default_workspace_is_program_folder(self):
        ws = harness.default_workspace()
        self.assertEqual(ws.name, "workspace")
        self.assertEqual(ws.parent, ROOT)
        self.assertEqual(harness.normalize_access_mode(None), harness.ACCESS_WORKSPACE)
        self.assertEqual(harness.normalize_access_mode("FULL"), harness.ACCESS_FULL)
        self.assertEqual(harness.normalize_access_mode("bogus"), harness.ACCESS_WORKSPACE)
        self.assertEqual(harness.ACCESS_MODES, [harness.ACCESS_WORKSPACE, harness.ACCESS_READONLY, harness.ACCESS_FULL])
        self.assertEqual(harness.access_mode_label("readonly"), "只读全盘")
        self.assertEqual(harness.access_mode_label("workspace"), "可读全盘 · 只写工作区")
        self.assertEqual(harness.access_mode_label("full"), "全部访问权限")

    def test_readonly_mode_denies_write_and_shell(self):
        ws = self.tmp / "ws"
        ws.mkdir()
        (ws / "note.txt").write_text("只读内容", encoding="utf-8")
        result = harness.execute_tool(
            "write_file", {"path": "a.txt", "content": "x"}, ws, access_mode=harness.ACCESS_READONLY
        )
        self.assertFalse(result["ok"])
        self.assertTrue(result["blocked"])
        self.assertIn("只读", result["content"])
        self.assertFalse((ws / "a.txt").exists())
        shell = harness.execute_tool(
            "run_shell", {"command": "Write-Output hi"}, ws, access_mode="readonly"
        )
        self.assertFalse(shell["ok"])
        self.assertTrue(shell["blocked"])
        self.assertIn("只读", shell["content"])
        read = harness.execute_tool(
            "read_file", {"path": "note.txt"}, ws, access_mode="readonly", admin_fn=lambda: True
        )
        self.assertTrue(read["ok"], read.get("content"))
        self.assertIn("只读内容", read["content"])

    def test_workspace_mode_allows_reads_anywhere_but_confines_writes(self):
        ws = self.tmp / "ws"
        ws.mkdir()
        outside = self.tmp / "outside.txt"
        outside.write_text("外面的秘密", encoding="utf-8")
        # Windows PowerShell 5.1 的 Get-Content 默认按 ANSI 读无 BOM 文件，
        # 所以给 shell 读的那份用纯 ASCII 内容；中文内容用 read_file 验证。
        shell_note = self.tmp / "outside-ascii.txt"
        shell_note.write_text("outside-secret", encoding="utf-8")
        # 读：整台电脑都能读
        for name, args, expect in (
            ("read_file", {"path": str(outside)}, "外面的秘密"),
            ("read_file", {"path": "../outside.txt"}, "外面的秘密"),
            ("list_dir", {"path": str(self.tmp)}, "outside.txt"),
            ("list_dir", {"path": ".."}, "outside.txt"),
        ):
            result = harness.execute_tool(name, args, ws, admin_fn=lambda: True)
            self.assertTrue(result["ok"], (name, args, result.get("content")))
            self.assertFalse(result["blocked"], (name, args))
            self.assertIn(expect, result["content"], (name, args))
        # 只读命令可以在任意目录跑
        for command, cwd, expect in (
            (f"Get-Content {shell_note}", "", "outside-secret"),
            ("Get-Content ..\\outside-ascii.txt", "", "outside-secret"),
            ("Write-Output hi", str(self.tmp), "hi"),
        ):
            args = {"command": command}
            if cwd:
                args["cwd"] = cwd
            result = harness.execute_tool("run_shell", args, ws, admin_fn=lambda: True)
            self.assertTrue(result["ok"], (command, result.get("content")))
            self.assertFalse(result["blocked"], command)
            self.assertIn(expect, result["content"], command)
        # 写：只能落在工作区里
        for name, args in (
            ("write_file", {"path": "../evil.txt", "content": "x"}),
            ("write_file", {"path": str(self.tmp / "evil2.txt"), "content": "x"}),
        ):
            result = harness.execute_tool(name, args, ws, admin_fn=lambda: True)
            self.assertFalse(result["ok"], (name, args))
            self.assertTrue(result["blocked"], (name, args))
            self.assertIn("只写工作区", result["content"])
            self.assertIn(str(ws), result["content"])
        self.assertFalse((self.tmp / "evil.txt").exists())
        self.assertFalse((self.tmp / "evil2.txt").exists())
        # 工作区内的读写、列目录、相对路径子目录都正常
        wrote = harness.execute_tool(
            "write_file", {"path": "sub/in.txt", "content": "里面的"}, ws, admin_fn=lambda: True
        )
        self.assertTrue(wrote["ok"], wrote.get("content"))
        self.assertEqual((ws / "sub" / "in.txt").read_text(encoding="utf-8"), "里面的")
        read = harness.execute_tool("read_file", {"path": "sub/in.txt"}, ws, admin_fn=lambda: True)
        self.assertTrue(read["ok"])
        self.assertIn("里面的", read["content"])
        listed = harness.execute_tool("list_dir", {"path": "."}, ws, admin_fn=lambda: True)
        self.assertTrue(listed["ok"])
        self.assertIn("sub", listed["content"])
        # run_shell：带写入动作时 cwd 必须在工作区内，命令里引用工作区外的路径会被拦
        for command in (
            f"Set-Content -Path {outside} -Value x",
            "Set-Content ..\\evil3.txt -Value x",
            "Set-Content ~\\secret.txt -Value x",
            "Set-Content $env:USERPROFILE\\secret.txt -Value x",
            "Set-Content D:\\Windows\\win.ini -Value x",
            "Set-Content .\\ok.txt -Value x; Copy-Item .\\ok.txt ..\\copy.txt",
        ):
            result = harness.execute_tool("run_shell", {"command": command}, ws, admin_fn=lambda: True)
            self.assertFalse(result["ok"], command)
            self.assertTrue(result["blocked"], command)
            self.assertIn("只写工作区", result["content"], command)
        bad_cwd = harness.execute_tool(
            "run_shell", {"command": "Set-Content out.txt -Value hi", "cwd": str(self.tmp)}, ws, admin_fn=lambda: True
        )
        self.assertFalse(bad_cwd["ok"])
        self.assertTrue(bad_cwd["blocked"])
        self.assertIn("只写工作区", bad_cwd["content"])
        self.assertFalse((self.tmp / "out.txt").exists())
        self.assertFalse((self.tmp / "evil3.txt").exists())
        # 工作区内的命令和相对路径照常放行
        (ws / "sub" / "ascii.txt").write_text("inside-text", encoding="utf-8")
        inside = harness.execute_tool(
            "run_shell", {"command": "Get-Content .\\sub\\ascii.txt"}, ws, admin_fn=lambda: True
        )
        self.assertTrue(inside["ok"], inside.get("content"))
        self.assertIn("inside-text", inside["content"])
        write_inside = harness.execute_tool(
            "run_shell",
            {"command": "Set-Content -Path .\\sub\\w.txt -Value written-inside"},
            ws,
            admin_fn=lambda: True,
        )
        self.assertTrue(write_inside["ok"], write_inside.get("content"))
        self.assertEqual((ws / "sub" / "w.txt").read_text(encoding="utf-8").strip(), "written-inside")

    def test_full_mode_allows_outside_without_precheck(self):
        ws = self.tmp / "ws"
        ws.mkdir()
        outside = self.tmp / "outside.txt"
        outside.write_text("外面的", encoding="utf-8")
        read = harness.execute_tool(
            "read_file", {"path": str(outside)}, ws, access_mode=harness.ACCESS_FULL, admin_fn=lambda: True
        )
        self.assertTrue(read["ok"], read.get("content"))
        self.assertIn("外面的", read["content"])
        target = self.tmp / "written.txt"
        wrote = harness.execute_tool(
            "write_file",
            {"path": str(target), "content": "全部访问写入"},
            ws,
            access_mode=harness.ACCESS_FULL,
            admin_fn=lambda: True,
        )
        self.assertTrue(wrote["ok"], wrote.get("content"))
        self.assertEqual(target.read_text(encoding="utf-8"), "全部访问写入")
        listed = harness.execute_tool(
            "list_dir", {"path": str(self.tmp)}, ws, access_mode=harness.ACCESS_FULL, admin_fn=lambda: True
        )
        self.assertTrue(listed["ok"])
        self.assertIn("outside.txt", listed["content"])
        # 全部访问权限仍然拦受保护的系统目录
        protected = harness.execute_tool(
            "write_file",
            {"path": str(Path.home() / "NTUSER.DAT")},
            ws,
            access_mode=harness.ACCESS_FULL,
            admin_fn=lambda: False,
        )
        self.assertFalse(protected["ok"])

    def test_system_hint_states_access_mode(self):
        ws = self.tmp / "ws"
        self.assertIn("可读全盘 · 只写工作区", harness.build_system_hint(ws, harness.ACCESS_WORKSPACE))
        self.assertIn("只读全盘", harness.build_system_hint(ws, harness.ACCESS_READONLY))
        self.assertIn("全部访问权限", harness.build_system_hint(ws, harness.ACCESS_FULL))
        for mode in harness.ACCESS_MODES:
            hint = harness.build_system_hint(ws, mode)
            self.assertIn("HARNESS 模式", hint)
            self.assertIn(harness.ADMIN_MESSAGE, hint)
            self.assertIn(str(Path(ws)), hint)

    def _run_agent(self, model, workspace, access_mode):
        return list(
            harness.run_agent(
                self.profile(model=model),
                [{"role": "user", "content": "做事"}],
                workspace=workspace,
                access_mode=access_mode,
                admin_fn=lambda: True,
            )
        )

    def test_run_agent_honours_readonly_mode(self):
        ws = self.tmp / "ws"
        ws.mkdir()
        events = self._run_agent("tool-model", ws, harness.ACCESS_READONLY)
        results = [e for e in events if e["type"] == "tool_result"]
        self.assertEqual(len(results), 2)
        # 只读：写文件被拦，列目录仍然可以
        self.assertTrue(results[0]["blocked"])
        self.assertFalse(results[0]["ok"])
        self.assertIn("只读", results[0]["content"])
        self.assertTrue(results[1]["ok"], results[1]["content"])
        self.assertFalse(results[1]["blocked"])
        self.assertFalse((ws / "hello.txt").exists())
        self.assertNotIn("admin_required", [e["type"] for e in events])
        # 第二次请求里模型看到的是拒绝原因，而不是真的结果
        second = _HarnessHandler.requests[-1]
        tool_msgs = [m for m in second["messages"] if m.get("role") == "tool"]
        self.assertTrue(tool_msgs)
        self.assertIn("只读", tool_msgs[0]["content"])

    def test_run_agent_honours_workspace_mode(self):
        ws = self.tmp / "ws"
        ws.mkdir()
        events = self._run_agent("tool-model", ws, harness.ACCESS_WORKSPACE)
        self.assertEqual((ws / "hello.txt").read_text(encoding="utf-8"), "HARNESS 写入成功")
        results = [e for e in events if e["type"] == "tool_result"]
        self.assertTrue(all(r["ok"] for r in results), [r["content"] for r in results])
        self.assertIn("HARNESS 模式", _HarnessHandler.requests[-1]["messages"][0]["content"])

    def test_run_agent_full_mode_prompts_model_for_full_access(self):
        ws = self.tmp / "ws"
        ws.mkdir()
        events = self._run_agent("tool-model", ws, harness.ACCESS_FULL)
        self.assertEqual((ws / "hello.txt").read_text(encoding="utf-8"), "HARNESS 写入成功")
        self.assertTrue(any(e["type"] == "done" for e in events))
        system = _HarnessHandler.requests[-1]["messages"][0]["content"]
        self.assertIn("全部访问权限", system)


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)
        self.db = Database(self.tmp / "test.db")
        self.profile_id = self.db.save_profile(
            {
                "name": "测试",
                "base_url": "https://example.com/v1",
                "api_key": "sk-pro-test",
                "model": "test-model",
                "reasoning_effort": "high",
                "send_thinking_off": 1,
            }
        )

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_profile_round_trip_and_encryption(self):
        profile = self.db.get_profile(self.profile_id)
        self.assertEqual(profile["api_key"], "sk-pro-test")
        self.assertEqual(profile["reasoning_effort"], "high")
        self.assertEqual(int(profile["send_thinking_off"]), 1)
        if sys.platform == "win32":
            raw = (self.tmp / "test.db").read_bytes()
            self.assertNotIn(b"sk-pro-test", raw)

    def test_session_message_order_and_search(self):
        session_id = self.db.create_session("测试会话", self.profile_id)
        self.db.add_message(session_id, "user", "搜索我")
        self.db.add_message(session_id, "assistant", "找到了")
        self.db.add_message(session_id, "user", "前后关键词后")
        messages = self.db.messages(session_id)
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user"])
        results = self.db.search("搜索")
        self.assertTrue(results)
        self.assertEqual(results[0]["session_title"], "测试会话")
        middle = self.db.search("关键词")
        self.assertTrue(middle)
        self.assertIn("关键词", middle[0]["content"])

    def test_delete_from_position(self):
        session_id = self.db.create_session("删除测试", self.profile_id)
        self.db.add_message(session_id, "user", "一")
        self.db.add_message(session_id, "assistant", "二")
        self.db.add_message(session_id, "user", "三")
        self.db.delete_messages_from_position(session_id, 1)
        self.assertEqual(len(self.db.messages(session_id)), 1)

    def test_usage_summary(self):
        session_id = self.db.create_session("用量", self.profile_id)
        self.db.add_message(
            session_id,
            "assistant",
            "x",
            model="m",
            usage={"total_tokens": 12, "prompt_tokens": 7, "completion_tokens": 5},
        )
        summary = self.db.usage_summary()
        self.assertEqual(summary["total"], 12)
        self.assertEqual(summary["by_model"]["m"], 12)


class TranscriptTests(unittest.TestCase):
    def test_ant_round_trip(self):
        messages = [
            {"role": "user", "content": "问题\n)]}"},
            {"role": "assistant", "content": "回答", "reasoning": "思考"},
        ]
        text = transcript.render_ant("标题", messages)
        title, parsed, _notes, _prompt = transcript.parse_ant(text)
        self.assertEqual(title, "标题")
        self.assertEqual(parsed[0]["content"], messages[0]["content"])
        self.assertEqual(parsed[1]["reasoning"], "思考")

    def test_lite_ant_file_import(self):
        messages = [{"role": "user", "content": "Flash 内容"}]
        text = transcript.render_ant("Flash ANT", messages)
        path = Path(__file__).parent / "_tmp" / "flash.ant"
        path.parent.mkdir(exist_ok=True)
        try:
            path.write_bytes(text.encode("gb18030", "replace"))
            title, parsed, _, _ = transcript.load_conversation(path)
            self.assertEqual(title, "Flash ANT")
            self.assertEqual(parsed[0]["content"], "Flash 内容")
        finally:
            path.unlink(missing_ok=True)

    def test_universal_sample_shape(self):
        text = (
            "title{[(通用)]}\nAPI{[(m)]}\nversion{[(Universal)]}\n"
            "ConversationNotes\n{[(\n备注\n)]}\nStart\n1\n"
            "user{{(第一问)]}\nAIthinking{[(想)]}\nAImaintext{[(第一答)]}\n"
            "2-1\nuser\n{{(\n分支问题\n)]}\nAImaintext{[(分支回答)]}\n"
            "error{[(503: 服务端错误)]}\nEnd\n"
        )
        title, messages, _, _ = transcript.parse_ant(text)
        self.assertEqual(title, "通用")
        self.assertEqual(sum(1 for m in messages if m["role"] == "user"), 2)
        self.assertFalse(any("error" in m for m in messages))

    def test_high_compat_and_no_bom(self):
        messages = [{"role": "user", "content": "高兼容"}]
        text = transcript.render_high_compat(
            "兼容", messages, api="m"
        )
        self.assertFalse(text.startswith("\ufeff"))
        title, parsed, _, _ = transcript.parse_json_conversation(json.loads(text))
        self.assertEqual(parsed[0]["content"], "高兼容")
        proprietary = transcript.render_ant("专有", messages)
        self.assertFalse(proprietary.startswith("\ufeff"))

    def test_tavern_extract(self):
        card = {
            "spec": "chara_card_v2",
            "data": {
                "name": "测试角色",
                "description": "设定",
                "first_mes": "你好",
                "character_book": {
                    "entries": [{"keys": ["关键词"], "content": "世界书内容"}]
                },
            },
        }
        text = tavern.character_markdown(card)
        self.assertIn("测试角色", text)
        self.assertIn("世界书内容", text)
        chat = "\n".join(
            [
                json.dumps({"name": "你", "is_user": True, "mes": "你好"}),
                json.dumps({"name": "角色", "is_user": False, "mes": "收到"}),
            ]
        )
        messages = tavern.parse_chat_jsonl(chat)
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1]["role"], "assistant")

    def test_block_editor_fixed_blocks(self):
        text = "title{[(T)]}\nStart\n1\nuser{[(hi)]}\nEnd\n"
        blocks = parse_blocks(text)
        fixed = [block.value for block in blocks if block.fixed]
        self.assertEqual(fixed, ["Start", "1", "End"])
        self.assertIn("title{[(T)]}", serialize_blocks(blocks))

    def test_json_messages(self):
        title, messages, _, _ = transcript.parse_json_conversation(
            {"title": "J", "messages": [{"role": "user", "content": "hi"}]}
        )
        self.assertEqual(title, "J")
        self.assertEqual(messages[0]["content"], "hi")

    def test_markdown_export(self):
        text = transcript.render_markdown(
            "标题", [{"role": "user", "content": "你好"}]
        )
        self.assertIn("# 标题", text)
        self.assertIn("## 你", text)


class SessionPromptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)
        self.db = Database(self.tmp / "test.db")
        self.profile_id = self.db.save_profile(
            {
                "name": "p",
                "base_url": "https://example.com/v1",
                "api_key": "k",
                "model": "m",
            }
        )

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_session_prompt_round_trip(self):
        session_id = self.db.create_session("带提示词", self.profile_id, "你是测试助手。")
        self.assertEqual(self.db.get_session(session_id)["system_prompt"], "你是测试助手。")
        self.db.set_session_prompt(session_id, "新的提示词")
        self.assertEqual(self.db.get_session(session_id)["system_prompt"], "新的提示词")

    def test_prompt_used_as_system_message(self):
        messages = [{"role": "user", "content": "hi"}]
        built = api.payload({"model": "m"}, messages, prompt="你只回答一个字。")
        self.assertEqual(built["messages"][0]["role"], "system")
        self.assertEqual(built["messages"][0]["content"], "你只回答一个字。")

    def test_thinking_off_sends_nothing_by_default(self):
        built = api.payload({"model": "m", "reasoning_effort": "off"}, [])
        self.assertNotIn("enable_thinking", built)
        self.assertNotIn("reasoning_effort", built)
        built_high = api.payload({"model": "m", "reasoning_effort": "high"}, [])
        self.assertEqual(built_high["reasoning_effort"], "high")
        self.assertNotIn("enable_thinking", built_high)

    def test_thinking_off_opt_in_flag(self):
        built = api.payload(
            {"model": "m", "reasoning_effort": "off", "send_thinking_off": 1}, []
        )
        self.assertIs(built.get("enable_thinking"), False)


class ApiTests(unittest.TestCase):
    def test_payload_keeps_history_and_attachments(self):
        profile = {
            "system_prompt": "系统",
            "model": "m",
            "max_tokens": 128,
            "temperature": 0.2,
            "top_p": 0.9,
            "reasoning_effort": "high",
            "stream": 1,
        }
        messages = [
            {
                "role": "user",
                "content": "看图",
                "attachments": [
                    {"kind": "image", "data_url": "data:image/png;base64,AAAA"}
                ],
            }
        ]
        built = api.payload(profile, messages)
        self.assertEqual(built["max_tokens"], 128)
        self.assertEqual(built["reasoning_effort"], "high")
        self.assertEqual(built["messages"][0]["role"], "system")
        parts = built["messages"][1]["content"]
        self.assertEqual(parts[0]["type"], "text")
        self.assertEqual(parts[1]["type"], "image_url")

    def test_secret(self):
        protected = secrets.protect("sk-test-1234")
        if sys.platform == "win32":
            self.assertTrue(protected.startswith("dpapi:"))
        self.assertEqual(secrets.unprotect(protected), "sk-test-1234")

    def test_env_report(self):
        report = envcheck.report()
        self.assertIn("Python", report)
        self.assertIn("PySide6", report)

    def test_tools(self):
        self.assertEqual(run_tool("Base64 编码", "hi"), "aGk=")
        self.assertEqual(run_tool("Base64 解码", "aGk="), "hi")
        self.assertIn('"a": 1', run_tool("JSON 格式化", '{"a":1}'))
        self.assertIn("tokens", run_tool("Token 估算", "hello"))
        image = run_tool("图片转 JSON", "data:image/png;base64,AAAA")
        self.assertIn('"kind": "image"', image)

    def test_context_limit_keeps_tail(self):
        messages = [
            {"role": "user", "content": "old " * 5000},
            {"role": "assistant", "content": "old answer " * 5000},
            {"role": "user", "content": "new"},
        ]
        kept, trimmed = api.limit_context(messages, 2000)
        self.assertTrue(trimmed)
        self.assertEqual(kept[-1]["content"], "new")
        self.assertEqual(kept[0]["role"], "user")


if __name__ == "__main__":
    unittest.main()
