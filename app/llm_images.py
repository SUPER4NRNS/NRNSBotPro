from __future__ import annotations

import base64
import mimetypes
import os
import re
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import aiohttp


_IMAGE_CQ = re.compile(r"\[CQ:image,[^\]]*\]")
_SUPPORTED_TYPES = {
    "image/jpeg", "image/png", "image/gif", "image/webp",
    "image/bmp", "image/heic", "image/heif",
}


def _limit(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        return min(max(int(os.getenv(name, str(default))), minimum), maximum)
    except ValueError:
        return default


def text_without_images(raw_message: str) -> str:
    """Remove only adapter-generated image tags; keep mentions and ordinary text."""
    return _IMAGE_CQ.sub("", str(raw_message)).strip()


def image_sources(message: dict[str, Any]) -> list[dict[str, str]]:
    """Read structured official attachments, never arbitrary URLs typed as text."""
    result = []
    for segment in message.get("message") or []:
        if not isinstance(segment, dict) or segment.get("type") != "image":
            continue
        data = segment.get("data") or {}
        url = str(data.get("url") or data.get("file") or "").strip()
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
            continue
        content_type = str(data.get("content_type") or "").split(";", 1)[0].lower()
        if content_type == "image/jpg":
            content_type = "image/jpeg"
        result.append({"url": url, "content_type": content_type})
    return result


async def _fetch_image(
    session: aiohttp.ClientSession,
    source: dict[str, str],
    max_bytes: int,
) -> tuple[bytes, str]:
    url = source["url"]
    async with session.get(url, allow_redirects=True) as response:
        if response.status != 200:
            raise ValueError(f"图片下载失败（HTTP {response.status}）")
        length = response.headers.get("Content-Length")
        if length and int(length) > max_bytes:
            raise ValueError(f"单张图片不能超过 {max_bytes // 1024 // 1024} MiB")
        chunks = []
        size = 0
        async for chunk in response.content.iter_chunked(64 * 1024):
            size += len(chunk)
            if size > max_bytes:
                raise ValueError(f"单张图片不能超过 {max_bytes // 1024 // 1024} MiB")
            chunks.append(chunk)
        content_type = (
            source.get("content_type")
            or str(response.content_type or "").split(";", 1)[0].lower()
            or mimetypes.guess_type(urlparse(url).path)[0]
            or ""
        )
        if content_type == "image/jpg":
            content_type = "image/jpeg"
    if content_type not in _SUPPORTED_TYPES:
        raise ValueError(f"不支持的图片格式：{content_type or '未知'}")
    if not chunks:
        raise ValueError("图片内容为空")
    return b"".join(chunks), content_type


ImageFetcher = Callable[
    [aiohttp.ClientSession, dict[str, str], int], Awaitable[tuple[bytes, str]]
]


async def load_image_parts(
    message: dict[str, Any],
    *,
    fetcher: ImageFetcher | None = None,
) -> list[dict[str, Any]]:
    """Download official image attachments and build OpenAI multimodal parts.

    Kimi does not accept external image URLs, so both fufu and FastGPT receive
    data URLs. Image bytes remain in memory and are never written to logs/data.
    """
    sources = image_sources(message)
    if not sources:
        return []
    max_count = _limit("LLM_IMAGE_MAX_COUNT", 4, 1, 8)
    max_bytes = _limit("LLM_IMAGE_MAX_BYTES", 10 * 1024 * 1024, 1024, 20 * 1024 * 1024)
    max_total = _limit("LLM_IMAGE_TOTAL_BYTES", 20 * 1024 * 1024, 1024, 50 * 1024 * 1024)
    timeout_seconds = _limit("LLM_IMAGE_TIMEOUT", 45, 5, 120)
    if len(sources) > max_count:
        raise ValueError(f"每条消息最多识别 {max_count} 张图片")

    parts = []
    total = 0
    timeout = aiohttp.ClientTimeout(total=timeout_seconds)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for source in sources:
            content, content_type = await (fetcher or _fetch_image)(session, source, max_bytes)
            total += len(content)
            if total > max_total:
                raise ValueError(f"每条消息的图片总大小不能超过 {max_total // 1024 // 1024} MiB")
            encoded = base64.b64encode(content).decode("ascii")
            parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:{content_type};base64,{encoded}"},
            })
    return parts
