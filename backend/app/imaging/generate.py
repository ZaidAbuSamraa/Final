"""Image-generation model behind one interface.

- pollinations: public endpoint, no key and no cost; can be slow or busy, so failures are expected and handled.
- openai_compatible: POST {IMAGE_BASE_URL}/images/generations (OpenAI, Together, a local server...), needs a key.
Only the visual prompt leaves the system: no brand name, brief or customer data.
"""
from __future__ import annotations

import asyncio
import base64
import io
import time
from dataclasses import dataclass
from urllib.parse import quote

import httpx
from PIL import Image

from ..config import Settings


class ImageError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, latency_ms: int = 0):
        super().__init__(message)
        self.retryable = retryable
        self.latency_ms = latency_ms


@dataclass
class GeneratedImage:
    image: Image.Image
    provider: str
    model: str
    latency_ms: int


def model_name(s: Settings) -> str:
    return s.image_model or f"{s.image_provider}-default"


def configured(s: Settings) -> bool:
    return s.image_provider == "pollinations" or (s.image_provider == "openai_compatible" and bool(s.image_api_key))


async def _request(s: Settings, client: httpx.AsyncClient, prompt: str, width: int, height: int, seed: int) -> bytes:
    base = s.image_base_url.rstrip("/")
    if s.image_provider == "pollinations":
        params = {"width": width, "height": height, "seed": seed, "private": "true", "safe": "true"}
        if s.image_model:
            params["model"] = s.image_model
        headers = {"Authorization": f"Bearer {s.image_api_key}"} if s.image_api_key else {}
        resp = await client.get(f"{base}/prompt/{quote(prompt, safe='')}", params=params, headers=headers)
    elif s.image_provider == "openai_compatible":
        if not s.image_api_key:
            raise ImageError("IMAGE_API_KEY is not set")
        resp = await client.post(f"{base}/images/generations", headers={"Authorization": f"Bearer {s.image_api_key}"},
                                 json={"model": s.image_model, "prompt": prompt, "size": f"{width}x{height}", "n": 1,
                                       "response_format": "b64_json"})
    else:
        raise ImageError("image generation is turned off (IMAGE_PROVIDER=none)")
    if resp.status_code == 429 or resp.status_code >= 500:
        raise ImageError(f"image provider is busy ({resp.status_code})", retryable=True)
    if resp.status_code >= 400:
        raise ImageError(f"image provider rejected the request ({resp.status_code})")
    if s.image_provider == "pollinations":
        return resp.content
    try:
        return base64.b64decode(resp.json()["data"][0]["b64_json"])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ImageError("unexpected image provider response") from exc


async def generate_image(s: Settings, prompt: str, width: int, height: int, seed: int, *,
                         fail: bool = False) -> GeneratedImage:
    """One attempt. The caller decides about retries and records every attempt."""
    started = time.perf_counter()

    def elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    if fail:
        raise ImageError("simulated model outage (fault injection)", retryable=True)
    try:
        async with httpx.AsyncClient(timeout=s.image_timeout_s, follow_redirects=False) as client:
            data = await _request(s, client, prompt, width, height, seed)
        image = await asyncio.to_thread(_decode, data)
    except httpx.TimeoutException as exc:
        raise ImageError("image provider timed out", retryable=True, latency_ms=elapsed()) from exc
    except httpx.HTTPError as exc:
        raise ImageError(f"could not reach the image provider: {type(exc).__name__}", retryable=True,
                         latency_ms=elapsed()) from exc
    except ImageError as exc:
        exc.latency_ms = elapsed()
        raise
    return GeneratedImage(image, s.image_provider, model_name(s), elapsed())


def _decode(data: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP"))
        image.load()
        return image.convert("RGB")
    except Exception as exc:  # noqa: BLE001 - any decoding problem means the provider sent something unusable
        raise ImageError("image provider returned data that is not an image", retryable=True) from exc
