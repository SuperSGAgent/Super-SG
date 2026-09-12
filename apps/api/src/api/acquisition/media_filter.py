from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

import cv2
import numpy as np
import zxingcpp
from PIL import Image, UnidentifiedImageError


@dataclass(frozen=True)
class ImageAssessment:
    accepted: bool
    reason: str | None = None
    width: int | None = None
    height: int | None = None


class FaceDetector(Protocol):
    def setInputSize(self, input_size: tuple[int, int]) -> None: ...

    def detect(self, image: np.ndarray) -> tuple[object, np.ndarray | None]: ...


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

    def __init__(self, *, face_detector: FaceDetector | None = None) -> None:
        if face_detector is not None:
            self._face_detector = face_detector
            return
        detector = cv2.FaceDetectorYN.create(
            str(
                Path(__file__).with_name("models")
                / "face_detection_yunet_2023mar.onnx"
            ),
            "",
            (320, 320),
            0.8,
            0.3,
            5000,
        )
        self._face_detector = detector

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
                # YuNet avoids the high false-positive rate of simple Haar
                # cascades on doors, furniture, and patterned room interiors.
                bgr = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
                if max(width, height) > 1280:
                    ratio = 1280 / max(width, height)
                    bgr = cv2.resize(
                        bgr, (round(width * ratio), round(height * ratio))
                    )
                input_height, input_width = bgr.shape[:2]
                self._face_detector.setInputSize((input_width, input_height))
                _result, faces = self._face_detector.detect(bgr)
                image_area = input_width * input_height
                if faces is not None and any(
                    float(face[2]) * float(face[3]) / image_area >= 0.004
                    for face in faces
                ):
                    return ImageAssessment(False, "face_detected", width, height)
        except (
            Image.DecompressionBombError,
            cv2.error,
            OSError,
            RuntimeError,
            UnidentifiedImageError,
            ValueError,
        ):
            return ImageAssessment(False, "invalid_image")
        return ImageAssessment(True, width=width, height=height)
