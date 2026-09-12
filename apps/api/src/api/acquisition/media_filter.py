from __future__ import annotations

import io
import re
from dataclasses import dataclass
from urllib.parse import urlparse

import zxingcpp
from PIL import Image, UnidentifiedImageError


@dataclass(frozen=True)
class ImageAssessment:
    accepted: bool
    reason: str | None = None
    width: int | None = None
    height: int | None = None


class ListingImageFilter:
    """High-precision filters for source chrome, thumbnails, and machine codes."""

    _max_bytes = 20_000_000
    _max_pixels = 40_000_000
    _noise_path = re.compile(
        r"(?:^|/)(?:logo(?:[._/-]|$)|imgdef/|install-(?:android|ios)|"
        r"(?:qr|qrcode|wechat|weixin|avatar|icon|banner)(?:[._/-]|$))",
        re.IGNORECASE,
    )
    _thumbnail_path = re.compile(r"/\d{2,4}x\d{2,4}/", re.IGNORECASE)

    def preflight(self, url: str) -> ImageAssessment:
        path = urlparse(url).path
        if self._noise_path.search(path):
            return ImageAssessment(False, "source_asset")
        if self._thumbnail_path.search(path):
            return ImageAssessment(False, "thumbnail")
        return ImageAssessment(True)

    def inspect(self, content: bytes) -> ImageAssessment:
        if len(content) > self._max_bytes:
            return ImageAssessment(False, "too_large")
        try:
            with Image.open(io.BytesIO(content)) as image:
                width, height = image.size
                if min(width, height) < 240:
                    return ImageAssessment(False, "too_small", width, height)
                if width * height > self._max_pixels:
                    return ImageAssessment(False, "too_large", width, height)
                image.load()
                if zxingcpp.read_barcodes(image):
                    return ImageAssessment(False, "machine_code", width, height)
        except (
            Image.DecompressionBombError,
            OSError,
            RuntimeError,
            UnidentifiedImageError,
            ValueError,
        ):
            return ImageAssessment(False, "invalid_image")
        return ImageAssessment(True, width=width, height=height)
