from __future__ import annotations

import base64
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pro import media
from pro.db import Database
from pro.media import (
    MEDIA_KINDS,
    MediaError,
    generate_image,
    generate_video,
    image_endpoint,
    video_endpoint,
)

# 1x1 透明 PNG，足够让 QPixmap 正常解码做缩略预览。
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)
# 任意“视频”字节；服务端/模块都不解析视频内容。
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"VIDEO-DATA" * 8


class _ServerState:
    def __init__(self):
        self.lock = threading.Lock()
        self.requests: list[dict] = []
        self.image_mode = "b64"  # b64 | url | url_same
        self.sora_prompt = ""
        self.xai_prompt = ""
        self.sora_polls = 0
        self.xai_polls = 0

    def reset(self):
        with self.lock:
            self.requests.clear()
            self.image_mode = "b64"
            self.sora_prompt = ""
            self.xai_prompt = ""
            self.sora_polls = 0
            self.xai_polls = 0

    def record(self, method, path, headers, body):
        item = {
            "method": method,
            "path": path,
            "headers": {k.lower(): v for k, v in headers.items()},
            "body": body,
        }
        if body:
            try:
                item["json"] = json.loads(body.decode("utf-8"))
            except Exception:
                item["json"] = None
        with self.lock:
            self.requests.append(item)

    def find(self, method=None, path=None):
        with self.lock:
            return [
                r
                for r in self.requests
                if (method is None or r["method"] == method)
                and (path is None or r["path"] == path)
            ]


MAIN = _ServerState()
CDN = _ServerState()


class _MainHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002 - 静默测试日志
        pass

    # -- helpers -----------------------------------------------------------
    def _base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def _cdn(self) -> str:
        return f"http://127.0.0.1:{CDN_PORT[0]}"

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or "0")
        return self.rfile.read(length) if length else b""

    def _send(self, status: int, body: bytes, content_type: str = "application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status: int = 200):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    # -- GET ---------------------------------------------------------------
    def do_GET(self):  # noqa: N802
        path = urlparse(self.path).path
        MAIN.record("GET", path, self.headers, b"")

        if path == "/img/pic.png":
            self._send(200, PNG_BYTES, "image/png")
            return
        if path == "/v1/videos/vid_001/content":
            if "sora-content-500" in MAIN.sora_prompt:
                self._json({"error": {"message": "content endpoint exploded"}}, 500)
                return
            self._send(200, VIDEO_BYTES, "video/mp4")
            return
        if path == "/v1/videos/vid_001":
            prompt = MAIN.sora_prompt
            if "VIDFAIL" in prompt:
                self._json(
                    {"id": "vid_001", "status": "failed", "error": {"message": "moderation blocked original text"}}
                )
                return
            if "VIDPENDING" in prompt:
                self._json({"id": "vid_001", "status": "in_progress"})
                return
            MAIN.sora_polls += 1
            if MAIN.sora_polls == 1:
                self._json({"id": "vid_001", "status": "in_progress", "progress": 40})
            else:
                self._json(
                    {"id": "vid_001", "status": "completed", "progress": 100, "video": {"url": f"{self._base()}/v1/videos/vid_001/content"}}
                )
            return
        if path in ("/xai/v1/videos/req_001", "/xai/v1/videos/req_alt"):
            prompt = MAIN.xai_prompt
            if "VIDFAIL" in prompt:
                self._json({"status": "failed", "error": "content policy violation: raw xai reason"})
                return
            if "VIDEXPIRE" in prompt:
                self._json({"status": "expired"})
                return
            if "VIDPENDING" in prompt:
                self._json({"status": "pending"})
                return
            MAIN.xai_polls += 1
            if MAIN.xai_polls == 1:
                self._json({"status": "pending"})
            else:
                self._json(
                    {"status": "done", "video": {"url": f"{self._cdn()}/cdn/video.mp4", "duration": 6}}
                )
            return
        self._json({"error": {"message": f"no route GET {path}"}}, 404)

    # -- POST --------------------------------------------------------------
    def do_POST(self):  # noqa: N802
        path = urlparse(self.path).path
        body = self._body()
        MAIN.record("POST", path, self.headers, body)
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            payload = {}

        if path == "/v1/images/generations":
            prompt = str(payload.get("prompt", ""))
            if "IMG500" in prompt:
                self._json({"error": {"message": "upstream image exploded: quota exceeded"}}, 500)
                return
            if MAIN.image_mode == "url":
                self._json({"data": [{"url": f"{self._cdn()}/img/pic.png"}]})
            elif MAIN.image_mode == "url_same":
                self._json({"data": [{"url": f"{self._base()}/img/pic.png"}]})
            else:
                self._json({"data": [{"b64_json": base64.b64encode(PNG_BYTES).decode("ascii")}]})
            return
        if path == "/v1/images/edits":
            if MAIN.image_mode == "err500":
                self._json({"error": {"message": "edit failed hard"}}, 500)
                return
            self._json({"data": [{"b64_json": base64.b64encode(PNG_BYTES).decode("ascii")}]})
            return
        if path == "/v1/videos":
            prompt = str(payload.get("prompt", ""))
            MAIN.sora_prompt = prompt
            MAIN.sora_polls = 0
            if "VID500" in prompt:
                self._json({"error": {"message": "sora create rejected: invalid size"}}, 500)
                return
            self._json({"id": "vid_001", "status": "queued"})
            return
        if path == "/xai/v1/videos/generations":
            prompt = str(payload.get("prompt", ""))
            MAIN.xai_prompt = prompt
            MAIN.xai_polls = 0
            if "VID500" in prompt:
                self._json({"error": "xai create rejected: bad model"}, 500)
                return
            if "XAI_ID" in prompt:
                self._json({"id": "req_alt"})
            else:
                self._json({"request_id": "req_001"})
            return
        self._json({"error": {"message": f"no route POST {path}"}}, 404)


class _CdnHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002
        pass

    def _send(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        path = urlparse(self.path).path
        CDN.record("GET", path, self.headers, b"")
        if path == "/img/pic.png":
            self._send(200, PNG_BYTES, "image/png")
        elif path == "/cdn/video.mp4":
            self._send(200, VIDEO_BYTES, "video/mp4")
        else:
            self._send(404, b'{"error":"not found"}', "application/json")


CDN_PORT = [0]
_SERVERS: list[ThreadingHTTPServer] = []


def setUpModule():
    main = ThreadingHTTPServer(("127.0.0.1", 0), _MainHandler)
    cdn = ThreadingHTTPServer(("127.0.0.1", 0), _CdnHandler)
    cdn.daemon_threads = True
    CDN_PORT[0] = cdn.server_address[1]
    _SERVERS.extend([main, cdn])
    for srv in (main, cdn):
        thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()


def tearDownModule():
    for srv in _SERVERS:
        try:
            srv.shutdown()
            srv.server_close()
        except Exception:
            pass


def _main_base() -> str:
    return f"http://127.0.0.1:{_SERVERS[0].server_address[1]}"


def _cdn_base() -> str:
    return f"http://127.0.0.1:{_SERVERS[1].server_address[1]}"


IMAGE_NAME_RE = re.compile(r"^image-\d{8}-\d{6}-[0-9a-f]{6}\.(png|jpg|webp|gif)$")
VIDEO_NAME_RE = re.compile(r"^video-\d{8}-\d{6}-[0-9a-f]{6}\.(mp4|webm|mov|mkv)$")


def _make_workdir() -> Path:
    """在系统临时目录下建一个唯一工作目录。

    不使用 ``tempfile.mkdtemp``：部分 Windows 受限环境里它创建的目录权限为
    0o700，之后在其下再建子目录会被拒绝；这里用显式 ``mkdir`` 创建，行为与
    用户真实保存目录一致。
    """
    base = Path(tempfile.gettempdir()) / f"agent-next-pro-media-test-{uuid.uuid4().hex[:12]}"
    base.mkdir(parents=True, exist_ok=True)
    return base


class _ServerTestCase(unittest.TestCase):
    def setUp(self):
        MAIN.reset()
        CDN.reset()
        self.tmp = _make_workdir()
        self.out = self.tmp / "out"
        self.base = _main_base()
        self.cdn_base = _cdn_base()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _image_settings(self, **overrides) -> dict:
        data = {
            "image_base_url": f"{self.base}/v1",
            "image_api_key": "sk-image-secret",
            "image_model": "gpt-image-1",
            "output_dir": str(self.out),
        }
        data.update(overrides)
        return data

    def _video_settings(self, **overrides) -> dict:
        data = {
            "video_base_url": f"{self.base}/v1",
            "video_api_key": "sk-video-secret",
            "video_model": "sora-2",
            "video_output_dir": str(self.out),
        }
        data.update(overrides)
        return data

    def _xai_settings(self, **overrides) -> dict:
        data = {
            "video_base_url": f"{self.base}/xai/v1",
            "video_api_key": "sk-xai-secret",
            "video_model": "grok-imagine-video",
            "video_output_dir": str(self.out),
        }
        data.update(overrides)
        return data


# ===========================================================================
# 端点与风格识别
# ===========================================================================


class EndpointTests(unittest.TestCase):
    def test_image_endpoint_variants(self):
        self.assertEqual(
            image_endpoint("https://api.openai.com/v1"), "https://api.openai.com/v1/images/generations"
        )
        self.assertEqual(
            image_endpoint("https://api.x.ai/v1/"), "https://api.x.ai/v1/images/generations"
        )
        self.assertEqual(
            image_endpoint("https://proxy.example.com/v1/images/generations"),
            "https://proxy.example.com/v1/images/generations",
        )
        self.assertEqual(
            image_endpoint("https://proxy.example.com/v1/images/generations/"),
            "https://proxy.example.com/v1/images/generations",
        )
        self.assertEqual(
            image_endpoint("http://127.0.0.1:9/v1"), "http://127.0.0.1:9/v1/images/generations"
        )
        with self.assertRaises(MediaError):
            image_endpoint("")
        with self.assertRaises(MediaError):
            image_endpoint("   ")

    def test_video_endpoint_openai(self):
        self.assertEqual(
            video_endpoint("https://api.openai.com/v1"), "https://api.openai.com/v1/videos"
        )
        self.assertEqual(
            video_endpoint("https://api.openai.com/v1/videos"), "https://api.openai.com/v1/videos"
        )
        self.assertEqual(
            video_endpoint("https://proxy.example.com/v1/", "openai"),
            "https://proxy.example.com/v1/videos",
        )
        # 代理地址不强制 openai 时默认 OpenAI Sora 风格
        self.assertEqual(
            video_endpoint("https://proxy.example.com/v1", "auto"),
            "https://proxy.example.com/v1/videos",
        )

    def test_video_endpoint_xai(self):
        self.assertEqual(
            video_endpoint("https://api.x.ai/v1"), "https://api.x.ai/v1/videos/generations"
        )
        self.assertEqual(
            video_endpoint("https://api.x.ai/v1/videos/generations"),
            "https://api.x.ai/v1/videos/generations",
        )
        self.assertEqual(
            video_endpoint("https://proxy.example.com/v1", "xai"),
            "https://proxy.example.com/v1/videos/generations",
        )
        # auto：根据 base_url 是否含 api.x.ai 判断
        self.assertEqual(
            video_endpoint("https://api.x.ai/v1/", "auto"),
            "https://api.x.ai/v1/videos/generations",
        )
        self.assertEqual(
            video_endpoint("https://API.X.AI/v1", "auto"),
            "https://API.X.AI/v1/videos/generations",
        )
        with self.assertRaises(MediaError):
            video_endpoint("")
        with self.assertRaises(MediaError):
            video_endpoint("https://api.openai.com/v1", "bogus")

    def test_media_kinds_constant(self):
        self.assertEqual(
            MEDIA_KINDS,
            [("image", "图片生成 / 绘画"), ("text_video", "文字生视频"), ("image_video", "图片生视频")],
        )


# ===========================================================================
# 图片生成
# ===========================================================================


class ImageGenerationTests(_ServerTestCase):
    def test_b64_json_saved_with_auth_and_payload(self):
        result = generate_image(
            self._image_settings(), "a red fox in snow", size="512x512", count=2
        )
        self.assertEqual(len(result["paths"]), 1)
        path = Path(result["paths"][0])
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent, self.out)
        self.assertRegex(path.name, IMAGE_NAME_RE)
        self.assertEqual(path.read_bytes(), PNG_BYTES)
        self.assertEqual(result["urls"], [])
        self.assertEqual(result["style"], "openai")
        self.assertIsInstance(result["raw"], dict)

        posts = MAIN.find("POST", "/v1/images/generations")
        self.assertEqual(len(posts), 1)
        req = posts[0]
        self.assertEqual(req["headers"].get("authorization"), "Bearer sk-image-secret")
        self.assertEqual(req["json"]["model"], "gpt-image-1")
        self.assertEqual(req["json"]["prompt"], "a red fox in snow")
        self.assertEqual(req["json"]["size"], "512x512")
        self.assertEqual(req["json"]["n"], 2)

    def test_url_from_third_party_cdn_does_not_leak_auth(self):
        MAIN.image_mode = "url"
        result = generate_image(self._image_settings(), "a cat on the moon")
        self.assertEqual(len(result["paths"]), 1)
        path = Path(result["paths"][0])
        self.assertRegex(path.name, IMAGE_NAME_RE)
        self.assertTrue(path.name.endswith(".png"))
        self.assertEqual(path.read_bytes(), PNG_BYTES)
        self.assertEqual(result["urls"], [f"{self.cdn_base}/img/pic.png"])

        cdn_hits = CDN.find("GET", "/img/pic.png")
        self.assertEqual(len(cdn_hits), 1)
        self.assertNotIn("authorization", cdn_hits[0]["headers"])

    def test_url_same_origin_download_carries_auth(self):
        MAIN.image_mode = "url_same"
        result = generate_image(self._image_settings(), "a mountain lake")
        self.assertEqual(len(result["paths"]), 1)
        self.assertEqual(Path(result["paths"][0]).read_bytes(), PNG_BYTES)
        same = MAIN.find("GET", "/img/pic.png")
        self.assertEqual(len(same), 1)
        self.assertEqual(same[0]["headers"].get("authorization"), "Bearer sk-image-secret")

    def test_xai_style_image_url_and_endpoint_with_suffix(self):
        MAIN.image_mode = "url"
        settings = self._image_settings(
            image_base_url=f"{self.base}/v1/images/generations", image_model="grok-2-image"
        )
        result = generate_image(settings, "a robot painting")
        self.assertEqual(len(result["paths"]), 1)
        # 图片接口两种风格地址相同；style 仅作信息性标记，xAI 同样走 /images/generations。
        self.assertEqual(result["style"], "openai")
        self.assertEqual(result["urls"], [f"{self.cdn_base}/img/pic.png"])
        self.assertEqual(len(MAIN.find("POST", "/v1/images/generations")), 1)
        self.assertEqual(CDN.find("GET", "/img/pic.png")[0]["headers"].get("authorization"), None)

    def test_reference_image_uses_edits_multipart(self):
        ref = self.tmp / "ref.png"
        ref.write_bytes(PNG_BYTES)
        result = generate_image(
            self._image_settings(), "make it look like a watercolor", reference_image=str(ref), size="256x256"
        )
        self.assertEqual(len(result["paths"]), 1)
        self.assertTrue(Path(result["paths"][0]).is_file())

        self.assertEqual(MAIN.find("POST", "/v1/images/generations"), [])
        posts = MAIN.find("POST", "/v1/images/edits")
        self.assertEqual(len(posts), 1)
        req = posts[0]
        self.assertEqual(req["headers"].get("authorization"), "Bearer sk-image-secret")
        ctype = req["headers"].get("content-type", "")
        self.assertTrue(ctype.startswith("multipart/form-data; boundary="), ctype)
        body = req["body"]
        self.assertIn(b'name="model"', body)
        self.assertIn(b"gpt-image-1", body)
        self.assertIn(b'name="prompt"', body)
        self.assertIn(b"make it look like a watercolor", body)
        self.assertIn(b'name="image"; filename="ref.png"', body)
        self.assertIn(b'name="n"', body)
        self.assertIn(b'name="size"', body)
        self.assertIn(b"256x256", body)
        self.assertIn(PNG_BYTES, body)

    def test_missing_reference_image_raises_before_network(self):
        with self.assertRaises(MediaError) as ctx:
            generate_image(
                self._image_settings(), "edit this", reference_image=str(self.tmp / "nope.png")
            )
        self.assertIn("参考图片不存在", str(ctx.exception))
        self.assertEqual(MAIN.find("POST"), [])

    def test_server_500_raises_media_error_with_original_message(self):
        with self.assertRaises(MediaError) as ctx:
            generate_image(self._image_settings(), "please IMG500 now")
        message = str(ctx.exception)
        self.assertIn("HTTP 500", message)
        self.assertIn("upstream image exploded: quota exceeded", message)
        self.assertEqual(list(self.out.glob("*")) if self.out.exists() else [], [])

    def test_empty_base_url_raises_media_error(self):
        with self.assertRaises(MediaError) as ctx:
            generate_image(self._image_settings(image_base_url=""), "hello")
        self.assertIn("image_base_url", str(ctx.exception))

    def test_empty_prompt_raises_media_error(self):
        with self.assertRaises(MediaError):
            generate_image(self._image_settings(), "   ")

    def test_httpx_error_wrapped_as_media_error(self):
        # 端口 9 (discard) 在 127.0.0.1 上通常直接拒绝连接。
        settings = self._image_settings(image_base_url="http://127.0.0.1:9/v1")
        with self.assertRaises(MediaError) as ctx:
            generate_image(settings, "unreachable", timeout=2)
        self.assertIsInstance(ctx.exception, MediaError)
        self.assertNotIsInstance(ctx.exception, OSError)

    def test_error_message_is_truncated_to_about_800_chars(self):
        with self.assertRaises(MediaError) as ctx:
            generate_image(self._image_settings(), "IMG500 " + "x" * 100)
        self.assertLess(len(str(ctx.exception)), 900)

    def test_output_dir_defaults_to_program_media_when_missing(self):
        settings = self._image_settings()
        settings.pop("output_dir")
        captured = {}

        def fake_download(client, url, **kwargs):
            captured["output_dir"] = kwargs["output_dir"]
            raise MediaError("stop before writing")

        MAIN.image_mode = "url"
        with mock.patch.object(media, "_download", side_effect=fake_download):
            with self.assertRaises(MediaError):
                generate_image(settings, "default dir probe")
        self.assertEqual(Path(captured["output_dir"]), ROOT / "media")

    def test_custom_filename_structure_and_count(self):
        # 服务端对 b64 每次只返回一项，但模块应逐个保存返回的 data 项。
        with mock.patch.object(
            media.httpx.Client,
            "request",
            return_value=mock.Mock(
                status_code=200,
                headers={"content-type": "application/json"},
                content=b"",
                json=lambda: {
                    "data": [
                        {"b64_json": base64.b64encode(PNG_BYTES).decode()},
                        {"b64_json": base64.b64encode(PNG_BYTES).decode()},
                    ]
                },
                text="",
            ),
        ):
            result = generate_image(self._image_settings(), "two images", count=2)
        self.assertEqual(len(result["paths"]), 2)
        self.assertNotEqual(result["paths"][0], result["paths"][1])
        for p in result["paths"]:
            self.assertRegex(Path(p).name, IMAGE_NAME_RE)
            self.assertTrue(Path(p).is_file())


# ===========================================================================
# 视频生成
# ===========================================================================


class OpenAIVideoTests(_ServerTestCase):
    def test_text_to_video_full_flow(self):
        logs: list[tuple[str, str]] = []
        result = generate_video(
            self._video_settings(),
            "a sunrise over the ocean",
            duration=8,
            timeout=10,
            poll_interval=0.01,
            logger=lambda tag, text: logs.append((tag, text)),
        )
        self.assertEqual(len(result["paths"]), 1)
        path = Path(result["paths"][0])
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent, self.out)
        self.assertRegex(path.name, VIDEO_NAME_RE)
        self.assertEqual(path.read_bytes(), VIDEO_BYTES)
        self.assertEqual(result["urls"], [f"{self.base}/v1/videos/vid_001/content"])
        self.assertEqual(result["style"], "openai")
        self.assertIsInstance(result["raw"], dict)

        # POST /videos：JSON、Bearer、model/prompt/seconds
        posts = MAIN.find("POST", "/v1/videos")
        self.assertEqual(len(posts), 1)
        req = posts[0]
        self.assertEqual(req["headers"].get("authorization"), "Bearer sk-video-secret")
        self.assertEqual(req["json"].get("model"), "sora-2")
        self.assertEqual(req["json"].get("prompt"), "a sunrise over the ocean")
        self.assertEqual(req["json"].get("seconds"), "8")
        self.assertNotIn("image", req["json"])
        self.assertNotIn("input_reference", req["json"])

        # 轮询 GET /videos/{id}（至少 2 次：in_progress -> completed），都带 Key
        polls = MAIN.find("GET", "/v1/videos/vid_001")
        self.assertGreaterEqual(len(polls), 2)
        for poll in polls:
            self.assertEqual(poll["headers"].get("authorization"), "Bearer sk-video-secret")

        # 下载 /videos/{id}/content 带 Key
        content = MAIN.find("GET", "/v1/videos/vid_001/content")
        self.assertEqual(len(content), 1)
        self.assertEqual(content[0]["headers"].get("authorization"), "Bearer sk-video-secret")

        self.assertTrue(any(tag == "MEDIA" for tag, _ in logs))

    def test_image_to_video_sends_data_url_and_input_reference(self):
        ref = self.tmp / "frame.png"
        ref.write_bytes(PNG_BYTES)
        result = generate_video(
            self._video_settings(),
            "the camera slowly pushes in",
            image_path=str(ref),
            duration=4,
            timeout=10,
            poll_interval=0.01,
        )
        self.assertEqual(len(result["paths"]), 1)
        self.assertEqual(Path(result["paths"][0]).read_bytes(), VIDEO_BYTES)

        payload = MAIN.find("POST", "/v1/videos")[0]["json"]
        expected = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode("ascii")
        self.assertEqual(payload.get("input_reference"), expected)
        self.assertEqual(payload.get("image"), {"url": expected})
        self.assertEqual(payload.get("prompt"), "the camera slowly pushes in")
        self.assertEqual(payload.get("seconds"), "4")

    def test_failed_status_raises_media_error_with_server_detail(self):
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._video_settings(), "VIDFAIL please", timeout=10, poll_interval=0.01
            )
        message = str(ctx.exception)
        self.assertIn("failed", message)
        self.assertIn("moderation blocked original text", message)
        self.assertEqual(list(self.out.glob("*")) if self.out.exists() else [], [])
        self.assertEqual(MAIN.find("GET", "/v1/videos/vid_001/content"), [])

    def test_create_500_raises_media_error_with_original_message(self):
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._video_settings(), "VID500 please", timeout=10, poll_interval=0.01
            )
        message = str(ctx.exception)
        self.assertIn("HTTP 500", message)
        self.assertIn("sora create rejected: invalid size", message)

    def test_content_endpoint_failure_raises_media_error(self):
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._video_settings(),
                "sora-content-500 probe",
                timeout=10,
                poll_interval=0.01,
            )
        message = str(ctx.exception)
        self.assertIn("content endpoint exploded", message)
        self.assertEqual(list(self.out.glob("*")) if self.out.exists() else [], [])

    def test_timeout_when_task_never_completes(self):
        started = time.monotonic()
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._video_settings(),
                "VIDPENDING forever",
                timeout=0.08,
                poll_interval=0.01,
            )
        elapsed = time.monotonic() - started
        self.assertIn("超时", str(ctx.exception))
        self.assertIn("in_progress", str(ctx.exception))
        self.assertLess(elapsed, 3.0)

    def test_pre_set_stop_event_prevents_polling_and_download(self):
        stop = threading.Event()
        stop.set()
        started = time.monotonic()
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._video_settings(),
                "should be cancelled",
                timeout=10,
                poll_interval=0.01,
                stop_event=stop,
            )
        self.assertIn("取消", str(ctx.exception))
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(MAIN.find("GET", "/v1/videos/vid_001"), [])
        self.assertEqual(MAIN.find("GET", "/v1/videos/vid_001/content"), [])
        self.assertEqual(len(MAIN.find("POST", "/v1/videos")), 1)

    def test_stop_event_cancels_during_polling(self):
        stop = threading.Event()

        def trigger():
            # 等第一次轮询发出后再触发取消
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                if MAIN.find("GET", "/v1/videos/vid_001"):
                    break
                time.sleep(0.005)
            stop.set()

        helper = threading.Thread(target=trigger, daemon=True)
        helper.start()
        started = time.monotonic()
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._video_settings(),
                "VIDPENDING cancel me",
                timeout=10,
                poll_interval=0.05,
                stop_event=stop,
            )
        helper.join(timeout=2)
        self.assertIn("取消", str(ctx.exception))
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertLessEqual(len(MAIN.find("GET", "/v1/videos/vid_001")), 2)

    def test_output_dir_reuses_output_dir_and_missing_video_output_dir(self):
        ref = self.tmp / "ref.png"
        ref.write_bytes(PNG_BYTES)
        settings = self._video_settings()
        settings.pop("video_output_dir")
        settings["output_dir"] = str(self.out / "via_output_dir")
        # 文字生视频时无需参考图；这里只检查目录解析
        result = generate_video(settings, "dir fallback", timeout=10, poll_interval=0.01)
        self.assertEqual(Path(result["paths"][0]).parent, self.out / "via_output_dir")

    def test_video_output_dir_takes_priority(self):
        settings = self._video_settings()
        settings["output_dir"] = str(self.out / "ignored_for_video")
        settings["video_output_dir"] = str(self.out / "video_only")
        result = generate_video(settings, "priority check", timeout=10, poll_interval=0.01)
        self.assertEqual(Path(result["paths"][0]).parent, self.out / "video_only")

    def test_empty_video_base_url_raises_media_error(self):
        with self.assertRaises(MediaError) as ctx:
            generate_video(self._video_settings(video_base_url=""), "hello")
        self.assertIn("video_base_url", str(ctx.exception))

    def test_missing_image_path_raises_media_error(self):
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._video_settings(),
                "hello",
                image_path=str(self.tmp / "missing.png"),
                timeout=10,
                poll_interval=0.01,
            )
        self.assertIn("参考图片不存在", str(ctx.exception))
        self.assertEqual(MAIN.find("POST"), [])

    def test_httpx_error_wrapped_as_media_error(self):
        settings = self._video_settings(video_base_url="http://127.0.0.1:9/v1")
        with self.assertRaises(MediaError) as ctx:
            generate_video(settings, "unreachable", timeout=2, poll_interval=0.01)
        self.assertIsInstance(ctx.exception, MediaError)


class XaiVideoTests(_ServerTestCase):
    def test_text_to_video_auto_or_explicit_xai(self):
        result = generate_video(
            self._xai_settings(),
            "a neon city at night, slow pan",
            duration=6,
            timeout=10,
            poll_interval=0.01,
            style="xai",
        )
        self.assertEqual(result["style"], "xai")
        self.assertEqual(len(result["paths"]), 1)
        path = Path(result["paths"][0])
        self.assertTrue(path.is_file())
        self.assertRegex(path.name, VIDEO_NAME_RE)
        self.assertEqual(path.read_bytes(), VIDEO_BYTES)
        self.assertEqual(result["urls"], [f"{self.cdn_base}/cdn/video.mp4"])
        self.assertEqual(result["raw"].get("status"), "done")

        posts = MAIN.find("POST", "/xai/v1/videos/generations")
        self.assertEqual(len(posts), 1)
        req = posts[0]
        self.assertEqual(req["headers"].get("authorization"), "Bearer sk-xai-secret")
        self.assertEqual(req["json"].get("model"), "grok-imagine-video")
        self.assertEqual(req["json"].get("prompt"), "a neon city at night, slow pan")
        self.assertEqual(req["json"].get("duration"), 6)
        self.assertNotIn("image", req["json"])
        self.assertNotIn("seconds", req["json"])

        # 按 request_id 轮询
        polls = MAIN.find("GET", "/xai/v1/videos/req_001")
        self.assertGreaterEqual(len(polls), 2)
        for poll in polls:
            self.assertEqual(poll["headers"].get("authorization"), "Bearer sk-xai-secret")
        # 第三方 CDN 下载不应泄露 Key
        cdn_hits = CDN.find("GET", "/cdn/video.mp4")
        self.assertEqual(len(cdn_hits), 1)
        self.assertNotIn("authorization", cdn_hits[0]["headers"])

    def test_image_to_video_sends_image_url_and_duration(self):
        ref = self.tmp / "ref.jpg"
        ref.write_bytes(b"\xff\xd8\xff\xe0" + b"fake-jpeg" * 4)
        result = generate_video(
            self._xai_settings(),
            "make the waves move",
            image_path=str(ref),
            duration=10,
            timeout=10,
            poll_interval=0.01,
            style="xai",
        )
        self.assertEqual(len(result["paths"]), 1)
        payload = MAIN.find("POST", "/xai/v1/videos/generations")[0]["json"]
        expected = "data:image/jpeg;base64," + base64.b64encode(ref.read_bytes()).decode("ascii")
        self.assertEqual(payload.get("image"), {"url": expected})
        self.assertEqual(payload.get("duration"), 10)
        self.assertEqual(payload.get("model"), "grok-imagine-video")

    def test_id_field_fallback_and_style_auto_via_suffix(self):
        # base 已含 /videos/generations 时 auto 也识别为 xAI；返回 {"id": ...} 也能轮询。
        settings = self._xai_settings(video_base_url=f"{self.base}/xai/v1/videos/generations")
        result = generate_video(
            settings,
            "XAI_ID fallback check",
            timeout=10,
            poll_interval=0.01,
            style="auto",
        )
        self.assertEqual(result["style"], "xai")
        self.assertEqual(len(result["paths"]), 1)
        self.assertEqual(Path(result["paths"][0]).read_bytes(), VIDEO_BYTES)
        self.assertEqual(len(MAIN.find("GET", "/xai/v1/videos/req_alt")), 2)

    def test_failed_status_raises_with_original_error(self):
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._xai_settings(),
                "VIDFAIL xai",
                timeout=10,
                poll_interval=0.01,
                style="xai",
            )
        message = str(ctx.exception)
        self.assertIn("failed", message)
        self.assertIn("content policy violation: raw xai reason", message)
        self.assertEqual(CDN.find("GET", "/cdn/video.mp4"), [])
        self.assertEqual(list(self.out.glob("*")) if self.out.exists() else [], [])

    def test_expired_status_raises_media_error(self):
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._xai_settings(),
                "VIDEXPIRE xai",
                timeout=10,
                poll_interval=0.01,
                style="xai",
            )
        self.assertIn("expired", str(ctx.exception))

    def test_create_error_raises_with_original_message(self):
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._xai_settings(),
                "VID500 xai",
                timeout=10,
                poll_interval=0.01,
                style="xai",
            )
        message = str(ctx.exception)
        self.assertIn("HTTP 500", message)
        self.assertIn("xai create rejected: bad model", message)

    def test_timeout_on_pending_xai_task(self):
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._xai_settings(),
                "VIDPENDING xai",
                timeout=0.08,
                poll_interval=0.01,
                style="xai",
            )
        self.assertIn("超时", str(ctx.exception))
        self.assertIn("pending", str(ctx.exception))

    def test_stop_event_cancels_xai_polling(self):
        stop = threading.Event()
        stop.set()
        with self.assertRaises(MediaError) as ctx:
            generate_video(
                self._xai_settings(),
                "pending then cancelled",
                timeout=10,
                poll_interval=0.01,
                stop_event=stop,
                style="xai",
            )
        self.assertIn("取消", str(ctx.exception))
        self.assertEqual(CDN.find("GET", "/cdn/video.mp4"), [])


# ===========================================================================
# UI：MediaDialog（offscreen）
# ===========================================================================


class _FakeParent:
    def __init__(self, db: Database, data_dir: Path):
        self.db = db
        self.data_dir = data_dir
        self.logs: list[tuple[str, str]] = []

    def append_log(self, tag: str, text: str) -> None:
        self.logs.append((tag, text))


class MediaDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        MAIN.reset()
        CDN.reset()
        self.tmp = _make_workdir()
        self.db = Database(self.tmp / "t.db")
        self.parent = _FakeParent(self.db, self.tmp)
        from pro.ui import media_dialog

        self.module = media_dialog

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers -----------------------------------------------------------
    def _make(self):
        from pro.ui.media_dialog import MediaDialog

        dlg = MediaDialog(self.parent)
        # offscreen 下未 show 的控件 isVisible() 恒为 False；统一显示以便断言可见性。
        dlg.show()
        self.app.processEvents()
        return dlg

    def _wait(self, predicate, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return True
            time.sleep(0.01)
        self.app.processEvents()
        return predicate()

    # -- tests -------------------------------------------------------------
    def test_defaults_without_saved_settings(self):
        from PySide6.QtWidgets import QLineEdit

        dlg = self._make()
        try:
            self.assertIn("媒体生成", dlg.windowTitle())
            self.assertIn("绘画", dlg.windowTitle())
            self.assertEqual(dlg.kind_combo.count(), 3)
            self.assertEqual(dlg.kind_combo.itemText(0), "图片生成 / 绘画")
            self.assertEqual(dlg.kind_combo.itemText(1), "文字生视频")
            self.assertEqual(dlg.kind_combo.itemText(2), "图片生视频")
            self.assertEqual(dlg.current_kind(), "image")
            self.assertEqual(dlg.image_base_url_edit.text(), "")
            self.assertEqual(dlg.image_api_key_edit.text(), "")
            self.assertEqual(dlg.image_model_edit.text(), "gpt-image-1")
            self.assertEqual(dlg.video_base_url_edit.text(), "")
            self.assertEqual(dlg.video_api_key_edit.text(), "")
            self.assertEqual(dlg.video_model_edit.text(), "sora-2")
            self.assertEqual(dlg.output_dir_edit.text(), str(self.tmp / "media"))
            self.assertEqual(
                dlg.image_api_key_edit.echoMode(), QLineEdit.EchoMode.Password
            )
            self.assertEqual(
                dlg.video_api_key_edit.echoMode(), QLineEdit.EchoMode.Password
            )
            self.assertFalse(dlg.generate_btn.isEnabled() is False)  # 空闲时可点
            self.assertEqual(dlg.generate_btn.objectName(), "Primary")
            self.assertFalse(dlg.progress_label.isVisible())
            self.assertEqual(dlg.result_paths, [])
            self.assertFalse(dlg.is_busy())
            w, h = dlg.width(), dlg.height()
            self.assertTrue(700 <= w <= 820, w)
            self.assertTrue(560 <= h <= 680, h)
        finally:
            dlg.close()

    def test_saved_settings_are_loaded_and_fields_write_back_to_db(self):
        self.db.set_setting("image_base_url", "https://api.openai.com/v1")
        self.db.set_setting("image_api_key", "sk-img-saved")
        self.db.set_setting("image_model", "dall-e-3")
        self.db.set_setting("video_base_url", "https://api.x.ai/v1")
        self.db.set_setting("video_api_key", "sk-vid-saved")
        self.db.set_setting("video_model", "grok-imagine-video")
        self.db.set_setting("media_output_dir", str(self.tmp / "custom-out"))

        dlg = self._make()
        try:
            self.assertEqual(dlg.image_base_url_edit.text(), "https://api.openai.com/v1")
            self.assertEqual(dlg.image_api_key_edit.text(), "sk-img-saved")
            self.assertEqual(dlg.image_model_edit.text(), "dall-e-3")
            self.assertEqual(dlg.video_base_url_edit.text(), "https://api.x.ai/v1")
            self.assertEqual(dlg.video_api_key_edit.text(), "sk-vid-saved")
            self.assertEqual(dlg.video_model_edit.text(), "grok-imagine-video")
            self.assertEqual(dlg.output_dir_edit.text(), str(self.tmp / "custom-out"))

            # 修改字段后调用保存配置 -> 全部写回 db
            dlg.image_base_url_edit.setText("https://proxy.example.com/v1")
            dlg.image_api_key_edit.setText("sk-img-new")
            dlg.image_model_edit.setText("gpt-image-1")
            dlg.video_base_url_edit.setText("https://api.openai.com/v1")
            dlg.video_api_key_edit.setText("sk-vid-new")
            dlg.video_model_edit.setText("sora-2")
            dlg.output_dir_edit.setText(str(self.tmp / "new-out"))
            dlg.save_btn.click()
            self.app.processEvents()

            self.assertEqual(self.db.get_setting("image_base_url"), "https://proxy.example.com/v1")
            self.assertEqual(self.db.get_setting("image_api_key"), "sk-img-new")
            self.assertEqual(self.db.get_setting("image_model"), "gpt-image-1")
            self.assertEqual(self.db.get_setting("video_base_url"), "https://api.openai.com/v1")
            self.assertEqual(self.db.get_setting("video_api_key"), "sk-vid-new")
            self.assertEqual(self.db.get_setting("video_model"), "sora-2")
            self.assertEqual(self.db.get_setting("media_output_dir"), str(self.tmp / "new-out"))
            self.assertIn("保存", dlg.status_text())
            self.assertIn(("CONFIG", "媒体生成配置已保存"), self.parent.logs)

            # 新构造的对话框读取到刚保存的值
            dlg2 = self._make()
            try:
                self.assertEqual(dlg2.image_api_key_edit.text(), "sk-img-new")
                self.assertEqual(dlg2.video_model_edit.text(), "sora-2")
                self.assertEqual(dlg2.output_dir_edit.text(), str(self.tmp / "new-out"))
            finally:
                dlg2.close()
        finally:
            dlg.close()

    def test_switching_kind_to_image_video_shows_reference_row(self):
        dlg = self._make()
        try:
            dlg.show()
            self.app.processEvents()
            self.assertFalse(dlg.reference_row.isVisible())

            dlg.kind_combo.setCurrentIndex(1)  # 文字生视频
            self.app.processEvents()
            self.assertEqual(dlg.current_kind(), "text_video")
            self.assertFalse(dlg.reference_row.isVisible())

            dlg.kind_combo.setCurrentIndex(2)  # 图片生视频
            self.app.processEvents()
            self.assertEqual(dlg.current_kind(), "image_video")
            self.assertTrue(dlg.reference_row.isVisible())
            self.assertTrue(dlg.reference_edit.isVisible())
            self.assertTrue(dlg.browse_reference_btn.isVisible())
            self.assertIn("动", dlg.prompt_edit.placeholderText())

            dlg.kind_combo.setCurrentIndex(0)
            self.app.processEvents()
            self.assertFalse(dlg.reference_row.isVisible())
            self.assertIn("画面", dlg.prompt_edit.placeholderText())

            # 程序化切换（非信号触发）也能同步显示参考图片行
            dlg.kind_combo.blockSignals(True)
            dlg.kind_combo.setCurrentIndex(2)
            dlg.kind_combo.blockSignals(False)
            dlg._on_kind_changed()
            self.app.processEvents()
            self.assertTrue(dlg.reference_row.isVisible())
        finally:
            dlg.close()

    def test_choose_reference_image_updates_edit(self):
        dlg = self._make()
        try:
            fake = str(self.tmp / "chosen.png")
            with mock.patch.object(
                self.module.QFileDialog,
                "getOpenFileName",
                return_value=(fake, "图片文件 (*.png)"),
            ) as picker:
                dlg.browse_reference_btn.click()
            picker.assert_called_once()
            self.assertEqual(dlg.reference_edit.text(), fake)
        finally:
            dlg.close()

    def test_choose_output_dir_updates_edit(self):
        dlg = self._make()
        try:
            target = str(self.tmp / "picked-out")
            with mock.patch.object(
                self.module.QFileDialog, "getExistingDirectory", return_value=target
            ) as picker:
                dlg.browse_output_btn.click()
            picker.assert_called_once()
            self.assertEqual(dlg.output_dir_edit.text(), target)
        finally:
            dlg.close()

    def test_validation_prompt_and_missing_base_url(self):
        dlg = self._make()
        try:
            # 空提示词
            dlg._start_generate()
            self.assertIn("提示词", dlg.status_text())
            self.assertFalse(dlg.is_busy())
            # 有提示词但未填接口地址
            dlg.prompt_edit.setPlainText("a quiet lake")
            dlg._start_generate()
            self.assertIn("image_base_url", dlg.status_text())
            self.assertFalse(dlg.is_busy())
            # 切换到视频：缺 video_base_url
            dlg.kind_combo.setCurrentIndex(1)
            dlg._start_generate()
            self.assertIn("video_base_url", dlg.status_text())
            self.assertFalse(dlg.is_busy())
            # 图片生视频：缺参考图片
            dlg.kind_combo.setCurrentIndex(2)
            dlg.video_base_url_edit.setText(self.base_url())
            dlg._start_generate()
            self.assertIn("参考图片", dlg.status_text())
            self.assertFalse(dlg.is_busy())
            # 参考图片路径不存在
            dlg.reference_edit.setText(str(self.tmp / "not-there.png"))
            dlg._start_generate()
            self.assertIn("参考图片不存在", dlg.status_text())
            self.assertFalse(dlg.is_busy())
            self.assertEqual(MAIN.find("POST"), [])
        finally:
            dlg.close()

    @staticmethod
    def base_url() -> str:
        return f"http://127.0.0.1:{_SERVERS[0].server_address[1]}/v1"

    def test_generate_image_success_shows_results_and_preview(self):
        sample = self.tmp / "sample-image.png"
        sample.write_bytes(PNG_BYTES)
        captured = {}

        def fake_generate(settings, prompt, **kwargs):
            captured["settings"] = settings
            captured["prompt"] = prompt
            captured["kwargs"] = kwargs
            return {"paths": [str(sample)], "urls": [], "style": "openai", "raw": {}}

        dlg = self._make()
        try:
            dlg.image_base_url_edit.setText(self.base_url())
            dlg.image_api_key_edit.setText("sk-ui-key")
            dlg.image_model_edit.setText("gpt-image-1")
            dlg.output_dir_edit.setText(str(self.tmp / "ui-out"))
            dlg.prompt_edit.setPlainText("a watercolor fox")
            with mock.patch.object(self.module.media, "generate_image", side_effect=fake_generate):
                dlg.generate_btn.click()
                # 生成期间按钮禁用、进度可见
                self.assertTrue(dlg.is_busy())
                self.assertFalse(dlg.generate_btn.isEnabled())
                self.assertTrue(dlg.progress_label.isVisible())
                self.assertIn("正在生成", dlg.progress_label.text())
                self.assertTrue(self._wait(lambda: not dlg.is_busy()))
            self.assertTrue(dlg.generate_btn.isEnabled())
            self.assertFalse(dlg.progress_label.isVisible())
            self.assertEqual(dlg.result_paths, [str(sample)])
            self.assertEqual(dlg.result_list.count(), 1)
            self.assertEqual(dlg.result_list.item(0).text(), str(sample))
            self.assertTrue(dlg.preview_label.isVisible())
            self.assertFalse(dlg.preview_label.pixmap().isNull())
            self.assertLessEqual(dlg.preview_label.width(), 360)
            self.assertLessEqual(dlg.preview_label.height(), 200)
            self.assertIn("生成完成", dlg.status_text())
            self.assertTrue(dlg.open_folder_btn.isEnabled())
            self.assertEqual(captured["prompt"], "a watercolor fox")
            self.assertEqual(captured["settings"]["image_base_url"], self.base_url())
            self.assertEqual(captured["settings"]["image_api_key"], "sk-ui-key")
            self.assertEqual(captured["settings"]["image_model"], "gpt-image-1")
            self.assertEqual(captured["settings"]["output_dir"], str(self.tmp / "ui-out"))
        finally:
            dlg.close()

    def test_generate_image_error_shown_in_status_label(self):
        def fake_generate(settings, prompt, **kwargs):
            raise MediaError("HTTP 500: image backend exploded")

        dlg = self._make()
        try:
            dlg.image_base_url_edit.setText(self.base_url())
            dlg.prompt_edit.setPlainText("boom")
            with mock.patch.object(self.module.media, "generate_image", side_effect=fake_generate):
                dlg.generate_btn.click()
                self.assertTrue(self._wait(lambda: not dlg.is_busy()))
            self.assertTrue(dlg.generate_btn.isEnabled())
            self.assertFalse(dlg.progress_label.isVisible())
            self.assertIn("HTTP 500: image backend exploded", dlg.status_text())
            self.assertIn("生成失败", dlg.status_text())
            self.assertEqual(dlg.result_paths, [])
            self.assertFalse(dlg.open_folder_btn.isEnabled())
        finally:
            dlg.close()

    def test_generate_text_video_through_mocked_worker(self):
        sample = self.tmp / "sample.mp4"
        sample.write_bytes(VIDEO_BYTES)
        captured = {}

        def fake_video(settings, prompt, **kwargs):
            captured["settings"] = settings
            captured["prompt"] = prompt
            captured["kwargs"] = kwargs
            return {
                "paths": [str(sample)],
                "urls": ["https://cdn.example.com/v.mp4"],
                "style": "openai",
                "raw": {"status": "completed"},
            }

        dlg = self._make()
        try:
            dlg.kind_combo.setCurrentIndex(1)
            dlg.video_base_url_edit.setText(self.base_url())
            dlg.video_api_key_edit.setText("sk-ui-video")
            dlg.video_model_edit.setText("sora-2")
            dlg.output_dir_edit.setText(str(self.tmp / "ui-video-out"))
            dlg.prompt_edit.setPlainText("ocean waves at dawn")
            with mock.patch.object(self.module.media, "generate_video", side_effect=fake_video):
                dlg._start_generate()
                self.assertTrue(self._wait(lambda: not dlg.is_busy()))
            self.assertEqual(dlg.result_paths, [str(sample)])
            self.assertEqual(dlg.result_list.count(), 1)
            self.assertFalse(dlg.preview_label.isVisible())
            self.assertTrue(dlg.open_folder_btn.isEnabled())
            self.assertIn("生成完成", dlg.status_text())
            self.assertIn("openai", dlg.status_text())
            self.assertEqual(captured["prompt"], "ocean waves at dawn")
            self.assertEqual(captured["settings"]["video_base_url"], self.base_url())
            self.assertEqual(captured["settings"]["video_api_key"], "sk-ui-video")
            self.assertEqual(captured["settings"]["video_model"], "sora-2")
            self.assertEqual(
                captured["settings"]["video_output_dir"], str(self.tmp / "ui-video-out")
            )
            self.assertIsNone(captured["kwargs"]["image_path"])
            self.assertIsInstance(captured["kwargs"]["stop_event"], threading.Event)
            self.assertFalse(captured["kwargs"]["stop_event"].is_set())
            self.assertEqual(captured["kwargs"]["style"], "auto")
        finally:
            dlg.close()

    def test_generate_image_video_passes_image_path(self):
        sample = self.tmp / "sample.mp4"
        sample.write_bytes(VIDEO_BYTES)
        ref = self.tmp / "ref.png"
        ref.write_bytes(PNG_BYTES)
        captured = {}

        def fake_video(settings, prompt, **kwargs):
            captured["image_path"] = kwargs.get("image_path")
            return {"paths": [str(sample)], "urls": [], "style": "xai", "raw": {}}

        dlg = self._make()
        try:
            dlg.kind_combo.setCurrentIndex(2)
            dlg.video_base_url_edit.setText(f"http://127.0.0.1:{_SERVERS[0].server_address[1]}/xai/v1")
            dlg.prompt_edit.setPlainText("animate the scene")
            dlg.reference_edit.setText(str(ref))
            with mock.patch.object(self.module.media, "generate_video", side_effect=fake_video):
                dlg._start_generate()
                self.assertTrue(self._wait(lambda: not dlg.is_busy()))
            self.assertEqual(captured["image_path"], str(ref))
            self.assertIn("生成完成", dlg.status_text())
            self.assertIn("xai", dlg.status_text())
        finally:
            dlg.close()

    def test_worker_error_including_video_failure(self):
        def fake_video(settings, prompt, **kwargs):
            raise MediaError("视频生成失败（status=failed）：content policy violation")

        dlg = self._make()
        try:
            dlg.kind_combo.setCurrentIndex(1)
            dlg.video_base_url_edit.setText(self.base_url())
            dlg.prompt_edit.setPlainText("bad prompt")
            with mock.patch.object(self.module.media, "generate_video", side_effect=fake_video):
                dlg._start_generate()
                self.assertTrue(self._wait(lambda: not dlg.is_busy()))
            self.assertIn("content policy violation", dlg.status_text())
            self.assertIn("生成失败", dlg.status_text())
            self.assertTrue(dlg.generate_btn.isEnabled())
            self.assertEqual(dlg.result_paths, [])
        finally:
            dlg.close()

    def test_closing_while_generating_sets_stop_event(self):
        captured = {}

        def fake_video(settings, prompt, **kwargs):
            event = kwargs["stop_event"]
            captured["event"] = event
            # 模拟可取消的长轮询：不断等待 stop_event
            while not event.wait(0.02):
                pass
            raise MediaError("已取消生成")

        dlg = self._make()
        dlg.kind_combo.setCurrentIndex(1)
        dlg.video_base_url_edit.setText(self.base_url())
        dlg.prompt_edit.setPlainText("a long video")
        with mock.patch.object(self.module.media, "generate_video", side_effect=fake_video):
            dlg._start_generate()
            self.assertTrue(self._wait(lambda: "event" in captured))
            self.assertTrue(dlg.is_busy())
            worker = dlg._worker
            self.assertIsNotNone(worker)
            self.assertTrue(worker.is_alive())
            dlg.close()
            self.app.processEvents()
            self.assertTrue(captured["event"].is_set())
            self.assertFalse(dlg.is_busy())
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            # 过期任务的结果不应回写状态
            status_after_close = dlg.status_text()
            self.app.processEvents()
            self.assertEqual(dlg.status_text(), status_after_close)
            self.assertEqual(dlg.result_paths, [])

    def test_cancel_button_sets_stop_event_and_shows_cancelled(self):
        captured = {}

        def fake_video(settings, prompt, **kwargs):
            event = kwargs["stop_event"]
            captured["event"] = event
            while not event.wait(0.02):
                pass
            raise MediaError("已取消生成")

        dlg = self._make()
        try:
            dlg.kind_combo.setCurrentIndex(1)
            dlg.video_base_url_edit.setText(self.base_url())
            dlg.prompt_edit.setPlainText("cancel me")
            with mock.patch.object(self.module.media, "generate_video", side_effect=fake_video):
                dlg._start_generate()
                self.assertTrue(self._wait(lambda: "event" in captured))
                self.assertTrue(dlg.cancel_btn.isVisible())
                dlg.cancel_btn.click()
                self.assertTrue(captured["event"].is_set())
                self.assertTrue(self._wait(lambda: not dlg.is_busy()))
            self.assertIn("取消", dlg.status_text())
            self.assertTrue(dlg.generate_btn.isEnabled())
            self.assertEqual(dlg.result_paths, [])
        finally:
            dlg.close()

    def test_unexpected_worker_exception_is_reported(self):
        def fake_generate(settings, prompt, **kwargs):
            raise RuntimeError("unexpected kaboom")

        dlg = self._make()
        try:
            dlg.image_base_url_edit.setText(self.base_url())
            dlg.prompt_edit.setPlainText("boom")
            with mock.patch.object(self.module.media, "generate_image", side_effect=fake_generate):
                dlg._start_generate()
                self.assertTrue(self._wait(lambda: not dlg.is_busy()))
            self.assertIn("RuntimeError: unexpected kaboom", dlg.status_text())
            self.assertTrue(dlg.generate_btn.isEnabled())
        finally:
            dlg.close()

    def test_open_folder_uses_configured_output_dir(self):
        dlg = self._make()
        try:
            target = self.tmp / "open-this"
            dlg.output_dir_edit.setText(str(target))
            # 尚无结果时按钮禁用；直接调用内部方法也应使用当前配置的输出目录。
            self.assertFalse(dlg.open_folder_btn.isEnabled())
            with mock.patch.object(self.module.os, "startfile", create=True) as startfile:
                dlg._open_output_folder()
            if sys.platform.startswith("win"):
                startfile.assert_called_once_with(str(target))
            self.assertTrue(target.is_dir())
            self.assertTrue(any("打开输出目录" in text for _, text in self.parent.logs))

            # 有结果后按钮可用；点击打开结果文件所在目录
            sample = self.tmp / "files" / "image-x.png"
            sample.parent.mkdir(parents=True, exist_ok=True)
            sample.write_bytes(PNG_BYTES)
            dlg.result_paths = [str(sample)]
            dlg.open_folder_btn.setEnabled(True)
            with mock.patch.object(self.module.os, "startfile", create=True) as startfile:
                dlg.open_folder_btn.click()
            if sys.platform.startswith("win"):
                startfile.assert_called_once_with(str(sample.parent))
        finally:
            dlg.close()

    def test_end_to_end_real_server_from_dialog(self):
        """不 mock 媒体模块：对话框 + 真实本地 HTTP 服务完整跑一遍。"""
        dlg = self._make()
        try:
            dlg.image_base_url_edit.setText(self.base_url())
            dlg.image_api_key_edit.setText("sk-e2e-image")
            dlg.output_dir_edit.setText(str(self.tmp / "e2e-out"))
            dlg.prompt_edit.setPlainText("end to end painting")
            dlg.generate_btn.click()
            self.assertTrue(self._wait(lambda: not dlg.is_busy(), timeout=10))
            self.assertEqual(len(dlg.result_paths), 1)
            path = Path(dlg.result_paths[0])
            self.assertTrue(path.is_file())
            self.assertEqual(path.parent, self.tmp / "e2e-out")
            self.assertRegex(path.name, IMAGE_NAME_RE)
            self.assertEqual(path.read_bytes(), PNG_BYTES)
            self.assertIn("生成完成", dlg.status_text())
            self.assertTrue(dlg.preview_label.isVisible())
            self.assertEqual(
                MAIN.find("POST", "/v1/images/generations")[0]["headers"].get("authorization"),
                "Bearer sk-e2e-image",
            )
        finally:
            dlg.close()

    def test_closing_dialog_never_started_is_safe(self):
        dlg = self._make()
        dlg.close()
        self.assertIsNone(dlg.stop_event)
        self.assertFalse(dlg.is_busy())


if __name__ == "__main__":
    unittest.main(verbosity=2)
