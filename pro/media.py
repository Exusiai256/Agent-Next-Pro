"""独立的媒体生成模块：图片生成 / 绘画、文字生视频、图片生视频。

只依赖 ``httpx`` 与标准库，不依赖 Qt，也不读写数据库。所有配置由调用方
以 ``settings`` dict 传入（通常来自 ``Database.get_setting`` 读取的键）。

支持的接口风格：

* 图片：OpenAI 兼容 ``POST {base}/images/generations``；有本地参考图时走
  ``POST {base}/images/edits``（multipart）。xAI 的图片接口同样位于
  ``{base}/images/generations``，响应里的 ``data[0].url`` 会被下载。
* 视频 OpenAI Sora 风格：``POST {base}/videos`` -> 轮询 ``GET {base}/videos/{id}``
  -> 完成后 ``GET {base}/videos/{id}/content`` 下载二进制。
* 视频 xAI 风格：``POST {base}/videos/generations`` -> 轮询
  ``GET {base}/videos/{request_id}`` -> 从 ``video.url`` / ``data[0].url`` /
  ``output.url`` 等字段取地址下载。
"""

from __future__ import annotations

import base64
import binascii
import json
import mimetypes
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlparse

import httpx

MEDIA_KINDS = [
    ("image", "图片生成 / 绘画"),
    ("text_video", "文字生视频"),
    ("image_video", "图片生视频"),
]

Logger = Callable[[str, str], None]

#: 出错信息里保留的服务端原话上限（字符）。
ERROR_LIMIT = 800

_DONE_STATUSES = {"completed", "succeeded", "done", "success"}
_FAILED_STATUSES = {"failed", "expired", "error", "cancelled", "canceled"}
_IMAGE_MIME_TO_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}
_VIDEO_MIME_TO_EXT = {
    "video/mp4": "mp4",
    "video/webm": "webm",
    "video/quicktime": "mov",
    "video/x-matroska": "mkv",
    "application/mp4": "mp4",
    "application/octet-stream": "mp4",
}
_IMAGE_ALLOWED_EXTS = {"png", "jpg", "jpeg", "webp", "gif"}
_VIDEO_ALLOWED_EXTS = {"mp4", "webm", "mov", "mkv"}

_IMAGE_SUFFIXES = ("/images/generations", "/images/edits")
_VIDEO_CREATE_SUFFIXES = ("/videos/generations", "/videos")

_PROGRAM_DIR = Path(__file__).resolve().parent.parent

__all__ = [
    "MEDIA_KINDS",
    "MediaError",
    "image_endpoint",
    "image_edit_endpoint",
    "video_endpoint",
    "generate_image",
    "generate_video",
]


class MediaError(Exception):
    """媒体生成失败。消息中尽量保留服务端返回的原文（截断到约 800 字）。"""


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------


def _clip(value: Any, limit: int = ERROR_LIMIT) -> str:
    text = "" if value is None else str(value)
    text = text.strip()
    if len(text) > limit:
        return text[:limit] + "…"
    return text


def _log(logger: Logger | None, tag: str, text: str) -> None:
    if logger is None:
        return
    try:
        logger(tag, _clip(text, 2000))
    except Exception:
        pass


def _setting(settings: dict, key: str) -> str:
    value = settings.get(key, "") if isinstance(settings, dict) else ""
    if value is None:
        return ""
    return str(value).strip()


def _default_output_dir() -> str:
    """程序目录（agent-next-pro）下的 ``media`` 目录。"""
    return str(_PROGRAM_DIR / "media")


def _resolve_style(base_url: str, style: str = "auto") -> str:
    value = (style or "auto").strip().lower()
    if value not in ("auto", "openai", "xai"):
        raise MediaError(f"未知的视频接口风格：{style!r}（可用：auto / openai / xai）")
    if value != "auto":
        return value
    lowered = (base_url or "").strip().lower()
    if "api.x.ai" in lowered or "/videos/generations" in lowered:
        return "xai"
    return "openai"


def _strip_suffix(url: str, suffixes: tuple[str, ...]) -> str:
    result = (url or "").strip().rstrip("/")
    for suffix in suffixes:
        if result.lower().endswith(suffix):
            result = result[: -len(suffix)].rstrip("/")
            break
    return result


def _origin(url: str) -> tuple[str, str, int | None] | None:
    try:
        parsed = urlparse(url)
        scheme = (parsed.scheme or "").lower()
        host = (parsed.hostname or "").lower()
        if not scheme or not host:
            return None
        port = parsed.port
        if port is None:
            port = 443 if scheme == "https" else 80 if scheme == "http" else None
        return scheme, host, port
    except ValueError:
        return None


def _same_origin(url: str, base_url: str) -> bool:
    """是否是同域（协议 + 主机 + 端口一致）；只有同域下载才附带 Key。"""
    left = _origin(url)
    right = _origin(base_url)
    return left is not None and right is not None and left == right


# ---------------------------------------------------------------------------
# 端点
# ---------------------------------------------------------------------------


def image_endpoint(base_url: str, style: str = "auto") -> str:
    """返回图片生成地址 ``{base}/images/generations``。

    ``base_url`` 可以带或不带 ``/images/generations`` 后缀；也允许只填到
    代理根路径。``style`` 仅为与视频接口保持一致的签名，图片两种风格地址相同。
    """
    base = (base_url or "").strip()
    if not base:
        raise MediaError("请先填写图片接口地址（image_base_url）")
    _resolve_style(base, style or "auto")
    return _strip_suffix(base, _IMAGE_SUFFIXES) + "/images/generations"


def image_edit_endpoint(base_url: str, style: str = "auto") -> str:
    """返回图片编辑（图生图）地址 ``{base}/images/edits``。"""
    base = (base_url or "").strip()
    if not base:
        raise MediaError("请先填写图片接口地址（image_base_url）")
    _resolve_style(base, style or "auto")
    return _strip_suffix(base, _IMAGE_SUFFIXES) + "/images/edits"


def video_endpoint(base_url: str, style: str = "auto") -> str:
    """返回创建视频任务的地址。

    * ``style="openai"``：``{base}/videos``
    * ``style="xai"``：``{base}/videos/generations``
    * ``style="auto"``：``base_url`` 含 ``api.x.ai``（或已带
      ``/videos/generations``）按 xAI，否则按 OpenAI Sora。
    """
    base = (base_url or "").strip()
    if not base:
        raise MediaError("请先填写视频接口地址（video_base_url）")
    resolved = _resolve_style(base, style or "auto")
    root = _strip_suffix(base, _VIDEO_CREATE_SUFFIXES)
    if resolved == "xai":
        return root + "/videos/generations"
    return root + "/videos"


# ---------------------------------------------------------------------------
# HTTP 辅助
# ---------------------------------------------------------------------------


def _auth_headers(api_key: str, *, json_body: bool = True) -> dict[str, str]:
    headers: dict[str, str] = {"Accept": "application/json"}
    if json_body:
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _error_message(status_code: int, content_type: str, body: bytes) -> str:
    """把 HTTP 错误响应的原文整理成 ``HTTP 500: <服务端原话>``（截断）。"""
    text = ""
    if body:
        try:
            text = body.decode("utf-8", errors="replace")
        except Exception:
            text = ""
    detail = ""
    stripped = text.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            data = json.loads(stripped)
        except Exception:
            data = None
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                detail = str(
                    err.get("message")
                    or err.get("detail")
                    or err.get("code")
                    or json.dumps(err, ensure_ascii=False)
                )
            elif err:
                detail = str(err)
            if not detail:
                for key in ("message", "detail", "msg", "error_description", "fail_reason"):
                    value = data.get(key)
                    if value:
                        detail = str(value)
                        break
        elif isinstance(data, list) and data:
            detail = json.dumps(data, ensure_ascii=False)
    if not detail:
        detail = stripped
    message = f"HTTP {status_code}"
    if detail:
        message += f": {_clip(detail)}"
    return message


def _raise_for_status(resp: httpx.Response) -> None:
    if resp.status_code >= 400:
        raise MediaError(
            _error_message(
                resp.status_code,
                resp.headers.get("content-type", ""),
                resp.content or b"",
            )
        )


def _request(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json_body: Any = None,
    data: dict[str, str] | None = None,
    files: dict[str, Any] | None = None,
    what: str = "请求",
) -> httpx.Response:
    try:
        return client.request(
            method, url, headers=headers, json=json_body, data=data, files=files
        )
    except httpx.HTTPError as exc:
        raise MediaError(f"{what}失败：{type(exc).__name__}: {exc}") from exc
    except OSError as exc:
        raise MediaError(f"{what}失败：{exc}") from exc


def _parse_json(resp: httpx.Response, what: str) -> dict:
    _raise_for_status(resp)
    try:
        data = resp.json()
    except Exception as exc:
        raise MediaError(
            f"{what}返回了无法解析的响应（HTTP {resp.status_code}）：{_clip(resp.text)}"
        ) from exc
    if not isinstance(data, dict):
        raise MediaError(f"{what}返回了非对象 JSON：{_clip(resp.text)}")
    return data


def _new_path(output_dir: Path, prefix: str, ext: str) -> Path:
    """``{prefix}-YYYYmmdd-HHMMSS-<6位随机>.<ext>``，保证同目录不重名。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    clean_ext = (ext or "").lstrip(".").lower() or "bin"
    for _ in range(64):
        candidate = output_dir / f"{prefix}-{stamp}-{secrets.token_hex(3)}.{clean_ext}"
        if not candidate.exists():
            return candidate
    return output_dir / f"{prefix}-{stamp}-{secrets.token_hex(8)}.{clean_ext}"


def _ext_from_content_type(content_type: str, mapping: dict[str, str], default: str = "") -> str:
    ctype = (content_type or "").split(";")[0].strip().lower()
    return mapping.get(ctype, default)


def _ext_from_url(url: str, allowed: set[str], default: str = "") -> str:
    try:
        suffix = Path(urlparse(url).path).suffix.lower().lstrip(".")
    except Exception:
        return default
    if suffix == "jpeg":
        suffix = "jpg"
    if suffix in allowed:
        return suffix
    return default


def _sniff_image_ext(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return "png"


def _download(
    client: httpx.Client,
    url: str,
    *,
    auth_headers: dict[str, str] | None,
    output_dir: Path,
    prefix: str,
    allowed_exts: set[str],
    mime_map: dict[str, str],
    default_ext: str,
    what: str = "下载文件",
) -> tuple[Path, str]:
    """流式下载到 ``output_dir``，扩展名按 content-type 或 URL 判断。"""
    headers: dict[str, str] = {"Accept": "*/*"}
    if auth_headers:
        headers.update(auth_headers)
    tmp_path: Path | None = None
    try:
        with client.stream("GET", url, headers=headers) as resp:
            if resp.status_code >= 400:
                body = resp.read()
                raise MediaError(
                    f"{what}失败："
                    + _error_message(
                        resp.status_code,
                        resp.headers.get("content-type", ""),
                        body or b"",
                    )
                )
            content_type = resp.headers.get("content-type", "")
            ext = (
                _ext_from_content_type(content_type, mime_map)
                or _ext_from_url(url, allowed_exts)
                or default_ext
            )
            target = _new_path(output_dir, prefix, ext)
            tmp_path = target.with_name(target.name + ".part")
            with open(tmp_path, "wb") as handle:
                for chunk in resp.iter_bytes():
                    if chunk:
                        handle.write(chunk)
            tmp_path.replace(target)
            tmp_path = None
            return target, content_type
    except MediaError:
        raise
    except httpx.HTTPError as exc:
        raise MediaError(f"{what}失败：{type(exc).__name__}: {exc}") from exc
    except OSError as exc:
        raise MediaError(f"{what}失败：{exc}") from exc
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _timeout_value(timeout: float) -> httpx.Timeout:
    total = max(1.0, float(timeout))
    return httpx.Timeout(total, connect=min(30.0, total))


# ---------------------------------------------------------------------------
# 图片生成 / 绘画
# ---------------------------------------------------------------------------


def generate_image(
    settings: dict,
    prompt: str,
    *,
    size: str = "1024x1024",
    count: int = 1,
    reference_image: str | None = None,
    timeout: float = 300,
    logger: Logger | None = None,
) -> dict:
    """生成图片（或基于本地参考图编辑）。

    返回 ``{"paths": [本地文件...], "urls": [远端地址...], "style": "openai"|"xai", "raw": 响应 JSON}``。
    出错抛 :class:`MediaError`，消息保留服务端原话（截断）。
    """
    settings = settings if isinstance(settings, dict) else {}
    prompt = str(prompt or "").strip()
    if not prompt:
        raise MediaError("提示词不能为空")
    base_url = _setting(settings, "image_base_url")
    if not base_url:
        raise MediaError("请先填写图片接口地址（image_base_url）")
    api_key = _setting(settings, "image_api_key")
    model = _setting(settings, "image_model") or "gpt-image-1"
    output_dir = Path(
        _setting(settings, "output_dir")
        or _setting(settings, "media_output_dir")
        or _default_output_dir()
    ).expanduser()
    style = _resolve_style(base_url, "auto")
    size = str(size or "1024x1024").strip() or "1024x1024"
    try:
        count = max(1, int(count))
    except (TypeError, ValueError):
        count = 1

    # 本地参考图 -> /images/edits；URL / data URL 或无参考图 -> /images/generations。
    ref_path: Path | None = None
    ref_remote = ""
    if reference_image:
        ref_text = str(reference_image).strip()
        if not ref_text:
            ref_path = None
        elif ref_text.lower().startswith(("http://", "https://", "data:")):
            ref_remote = ref_text
        else:
            ref_path = Path(ref_text).expanduser()
            if not ref_path.is_file():
                raise MediaError(f"参考图片不存在：{ref_text}")

    if ref_remote:
        _log(logger, "MEDIA", "参考图片是远端地址，/images/generations 不做图生图，已忽略")

    with httpx.Client(timeout=_timeout_value(timeout), follow_redirects=True) as client:
        if ref_path is not None:
            url = image_edit_endpoint(base_url, style)
            mime = mimetypes.guess_type(ref_path.name)[0] or "image/png"
            try:
                image_bytes = ref_path.read_bytes()
            except OSError as exc:
                raise MediaError(f"读取参考图片失败：{exc}") from exc
            _log(
                logger,
                "MEDIA",
                f"POST {url}（图生图/编辑）model={model} size={size} n={count}",
            )
            resp = _request(
                client,
                "POST",
                url,
                headers=_auth_headers(api_key, json_body=False),
                data={
                    "model": model,
                    "prompt": prompt,
                    "n": str(count),
                    "size": size,
                },
                files={"image": (ref_path.name, image_bytes, mime)},
                what="图片编辑请求",
            )
        else:
            url = image_endpoint(base_url, style)
            payload = {
                "model": model,
                "prompt": prompt,
                "n": count,
                "size": size,
            }
            _log(logger, "MEDIA", f"POST {url} model={model} size={size} n={count}")
            resp = _request(
                client,
                "POST",
                url,
                headers=_auth_headers(api_key),
                json_body=payload,
                what="图片生成请求",
            )

        data = _parse_json(resp, "图片生成接口")
        items = data.get("data")
        if not isinstance(items, list):
            items = []
        if not items and any(key in data for key in ("b64_json", "url")):
            items = [data]

        paths: list[str] = []
        urls: list[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            b64 = item.get("b64_json") or item.get("b64") or item.get("base64")
            if b64:
                text = str(b64).strip()
                if text.lower().startswith("data:") and "," in text:
                    text = text.split(",", 1)[1]
                try:
                    raw = base64.b64decode(text, validate=False)
                except (binascii.Error, ValueError) as exc:
                    raise MediaError(f"图片接口返回的 b64_json 无法解码：{exc}") from exc
                if not raw:
                    continue
                ext = _sniff_image_ext(raw)
                target = _new_path(output_dir, "image", ext)
                try:
                    target.write_bytes(raw)
                except OSError as exc:
                    raise MediaError(f"保存图片失败：{exc}") from exc
                paths.append(str(target))
                continue
            remote = item.get("url") or item.get("image_url")
            if remote:
                remote = str(remote).strip()
                # 仅在与接口同域时附带 Authorization，避免 Key 泄露给第三方。
                dl_auth = (
                    {"Authorization": f"Bearer {api_key}"}
                    if api_key and _same_origin(remote, base_url)
                    else {}
                )
                target, _ctype = _download(
                    client,
                    remote,
                    auth_headers=dl_auth,
                    output_dir=output_dir,
                    prefix="image",
                    allowed_exts=_IMAGE_ALLOWED_EXTS,
                    mime_map=_IMAGE_MIME_TO_EXT,
                    default_ext="png",
                    what="下载图片",
                )
                paths.append(str(target))
                urls.append(remote)

        if not paths:
            raise MediaError(
                "图片接口响应中没有可用的 b64_json 或 url："
                + _clip(json.dumps(data, ensure_ascii=False))
            )

    _log(logger, "MEDIA", f"图片生成完成，已保存 {len(paths)} 个文件")
    return {"paths": paths, "urls": urls, "style": style, "raw": data}


# ---------------------------------------------------------------------------
# 视频生成
# ---------------------------------------------------------------------------


def _status_of(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    raw = data.get("status") or data.get("state")
    if isinstance(raw, dict):
        raw = raw.get("status") or raw.get("state")
    if raw:
        return str(raw).strip().lower()
    # 某些代理把状态放在 data[0] / output / video 里。
    for key in ("data", "output", "outputs", "video"):
        value = data.get(key)
        if isinstance(value, list) and value and isinstance(value[0], dict):
            nested = value[0].get("status") or value[0].get("state")
            if nested:
                return str(nested).strip().lower()
        elif isinstance(value, dict):
            nested = value.get("status") or value.get("state")
            if nested:
                return str(nested).strip().lower()
    return ""


def _error_of(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    err = data.get("error")
    if err:
        if isinstance(err, dict):
            return str(
                err.get("message")
                or err.get("detail")
                or err.get("code")
                or json.dumps(err, ensure_ascii=False)
            )
        return str(err)
    for key in ("fail_reason", "failure_reason"):
        value = data.get(key)
        if value:
            return str(value)
    return ""


def _first_str(*values: Any) -> str:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _extract_video_url(data: Any) -> str:
    """从 xAI / 常见代理的完成响应里取视频下载地址。"""
    if not isinstance(data, dict):
        return ""
    candidates: list[Any] = []
    video = data.get("video")
    if isinstance(video, dict):
        candidates += [video.get("url"), video.get("video_url"), video.get("download_url")]
    elif isinstance(video, str):
        candidates.append(video)
    candidates += [data.get("url"), data.get("video_url"), data.get("download_url")]
    for key in ("data", "output", "outputs", "videos", "result"):
        value = data.get(key)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    candidates += [
                        item.get("url"),
                        item.get("video_url"),
                        item.get("download_url"),
                    ]
                    nested = item.get("video")
                    if isinstance(nested, dict):
                        candidates.append(nested.get("url"))
                    elif isinstance(nested, str):
                        candidates.append(nested)
        elif isinstance(value, dict):
            candidates += [value.get("url"), value.get("video_url"), value.get("download_url")]
            nested = value.get("video")
            if isinstance(nested, dict):
                candidates.append(nested.get("url"))
            elif isinstance(nested, str):
                candidates.append(nested)
    return _first_str(*candidates)


def _data_url_for_image(image_path: str) -> str:
    text = str(image_path).strip()
    if not text:
        raise MediaError("参考图片路径为空")
    if text.lower().startswith("data:"):
        return text
    path = Path(text).expanduser()
    if not path.is_file():
        raise MediaError(f"参考图片不存在：{text}")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise MediaError(f"读取参考图片失败：{exc}") from exc
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def generate_video(
    settings: dict,
    prompt: str,
    *,
    image_path: str | None = None,
    duration: int = 5,
    timeout: float = 900,
    poll_interval: float = 3.0,
    stop_event: threading.Event | None = None,
    logger: Logger | None = None,
    style: str = "auto",
) -> dict:
    """生成视频（文字生视频 / 图片生视频）。

    ``image_path`` 有值即图片生视频（本地图片会被编码为 data URL，也接受
    http(s) / data URL）。``style`` 可取 ``auto`` / ``openai`` / ``xai``。
    轮询使用 ``stop_event.wait(poll_interval)``，可被取消；``timeout`` 为总时长。

    返回 ``{"paths": [本地 mp4...], "urls": [远端地址...], "style": "openai"|"xai", "raw": 最终轮询响应}``。
    出错抛 :class:`MediaError`，消息保留服务端原话（截断）。
    """
    settings = settings if isinstance(settings, dict) else {}
    prompt = str(prompt or "").strip()
    if not prompt:
        raise MediaError("提示词不能为空")
    base_url = _setting(settings, "video_base_url")
    if not base_url:
        raise MediaError("请先填写视频接口地址（video_base_url）")
    api_key = _setting(settings, "video_api_key")
    resolved = _resolve_style(base_url, style)
    model = _setting(settings, "video_model") or (
        "grok-imagine-video" if resolved == "xai" else "sora-2"
    )
    output_dir = Path(
        _setting(settings, "video_output_dir")
        or _setting(settings, "output_dir")
        or _setting(settings, "media_output_dir")
        or _default_output_dir()
    ).expanduser()
    try:
        duration_value = int(duration)
    except (TypeError, ValueError):
        duration_value = 5
    try:
        poll = max(0.0, float(poll_interval))
    except (TypeError, ValueError):
        poll = 3.0
    try:
        total_timeout = max(0.0, float(timeout))
    except (TypeError, ValueError):
        total_timeout = 900.0

    data_url: str | None = None
    if image_path:
        data_url = _data_url_for_image(image_path)

    root = _strip_suffix(base_url, _VIDEO_CREATE_SUFFIXES)
    create_url = video_endpoint(base_url, resolved)

    if resolved == "xai":
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "duration": duration_value,
        }
        if data_url:
            payload["image"] = {"url": data_url}
    else:
        payload = {
            "model": model,
            "prompt": prompt,
            "seconds": str(duration_value),
        }
        video_size = _setting(settings, "video_size")
        if video_size:
            payload["size"] = video_size
        if data_url:
            # Sora 风格：同时给出 image.url 与 input_reference（data URL）。
            payload["image"] = {"url": data_url}
            payload["input_reference"] = data_url

    deadline = time.monotonic() + total_timeout
    create_headers = _auth_headers(api_key)
    _log(
        logger,
        "MEDIA",
        f"POST {create_url}（style={resolved}）model={model} duration={duration_value}"
        + (" image-to-video" if data_url else " text-to-video"),
    )

    with httpx.Client(
        timeout=_timeout_value(max(total_timeout, 30.0)), follow_redirects=True
    ) as client:
        resp = _request(
            client,
            "POST",
            create_url,
            headers=create_headers,
            json_body=payload,
            what="创建视频任务",
        )
        created = _parse_json(resp, "视频生成接口")
        task_id = _first_str(
            created.get("request_id"),
            created.get("id"),
            created.get("task_id"),
            created.get("video_id"),
        )
        if not task_id:
            raise MediaError(
                "视频生成接口未返回任务 id（request_id / id）："
                + _clip(json.dumps(created, ensure_ascii=False))
            )
        _log(logger, "MEDIA", f"视频任务已创建：{task_id}（style={resolved}）")
        safe_id = quote(task_id, safe="")
        query_url = f"{root}/videos/{safe_id}"

        target: Path | None = None
        download_url = ""
        last: dict = created

        while target is None:
            if stop_event is not None and stop_event.is_set():
                raise MediaError("已取消生成")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MediaError(
                    f"视频生成超时（{total_timeout:g} 秒），任务 {task_id} 最后状态："
                    f"{_status_of(last) or 'unknown'}"
                )
            _log(logger, "MEDIA", f"GET {query_url}")
            resp = _request(
                client,
                "GET",
                query_url,
                headers=create_headers,
                what="查询视频任务",
            )
            last = _parse_json(resp, "视频任务查询接口")
            status = _status_of(last)
            error_text = _error_of(last)
            raw_text = _clip(json.dumps(last, ensure_ascii=False))

            if resolved == "xai":
                if status in _FAILED_STATUSES or (
                    error_text and status not in _DONE_STATUSES
                ):
                    raise MediaError(
                        f"视频生成失败（status={status or 'unknown'}）："
                        + _clip(error_text or raw_text)
                    )
                remote = (
                    _extract_video_url(last)
                    if (status in _DONE_STATUSES or not status)
                    else ""
                )
                if status in _DONE_STATUSES and not remote:
                    raise MediaError(
                        "视频任务已完成但响应中没有视频地址（video.url / data[0].url / output.url）："
                        + raw_text
                    )
                if remote:
                    _log(logger, "MEDIA", f"视频任务完成，下载：{remote}")
                    # 仅同域下载附带 Authorization，避免把 Key 发给第三方 CDN。
                    dl_auth = (
                        {"Authorization": f"Bearer {api_key}"}
                        if api_key and _same_origin(remote, base_url)
                        else {}
                    )
                    target, _ctype = _download(
                        client,
                        remote,
                        auth_headers=dl_auth,
                        output_dir=output_dir,
                        prefix="video",
                        allowed_exts=_VIDEO_ALLOWED_EXTS,
                        mime_map=_VIDEO_MIME_TO_EXT,
                        default_ext="mp4",
                        what="下载视频",
                    )
                    download_url = remote
                    break
            else:
                if status in _FAILED_STATUSES:
                    raise MediaError(
                        f"视频生成失败（status={status or 'unknown'}）："
                        + _clip(error_text or raw_text)
                    )
                if status in _DONE_STATUSES:
                    content_url = f"{root}/videos/{safe_id}/content"
                    dl_auth = {"Authorization": f"Bearer {api_key}"} if api_key else {}
                    _log(logger, "MEDIA", f"视频任务完成，下载：{content_url}")
                    try:
                        target, _ctype = _download(
                            client,
                            content_url,
                            auth_headers=dl_auth,
                            output_dir=output_dir,
                            prefix="video",
                            allowed_exts=_VIDEO_ALLOWED_EXTS,
                            mime_map=_VIDEO_MIME_TO_EXT,
                            default_ext="mp4",
                            what="下载视频",
                        )
                        download_url = content_url
                    except MediaError:
                        fallback = _extract_video_url(last)
                        if not fallback or fallback == content_url:
                            raise
                        fallback_auth = (
                            dl_auth if _same_origin(fallback, base_url) else {}
                        )
                        target, _ctype = _download(
                            client,
                            fallback,
                            auth_headers=fallback_auth,
                            output_dir=output_dir,
                            prefix="video",
                            allowed_exts=_VIDEO_ALLOWED_EXTS,
                            mime_map=_VIDEO_MIME_TO_EXT,
                            default_ext="mp4",
                            what="下载视频",
                        )
                        download_url = fallback
                    break

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MediaError(
                    f"视频生成超时（{total_timeout:g} 秒），任务 {task_id} 最后状态："
                    f"{status or 'unknown'}"
                )
            wait_for = min(poll, remaining)
            if stop_event is not None:
                if stop_event.wait(wait_for):
                    raise MediaError("已取消生成")
            else:
                time.sleep(wait_for)

        if target is None:  # pragma: no cover - 防御性分支
            raise MediaError("视频生成未产生文件")

    _log(logger, "MEDIA", f"视频生成完成：{target}")
    return {
        "paths": [str(target)],
        "urls": [download_url] if download_url else [],
        "style": resolved,
        "raw": last,
    }
