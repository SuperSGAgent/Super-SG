from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Protocol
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
    furnishing_objects: tuple[tuple[str, float], ...] = ()


class FaceDetector(Protocol):
    def setInputSize(self, input_size: tuple[int, int]) -> None: ...

    def detect(self, image: np.ndarray) -> tuple[object, np.ndarray | None]: ...


class FurnitureDetector(Protocol):
    def detect(self, image: np.ndarray) -> tuple[tuple[str, float], ...]: ...


class YoloFurnitureDetector:
    """COCO furniture detector backed by the Apache-2.0 YOLOX-Tiny model."""

    _input_size = 416
    _classes: ClassVar[dict[int, str]] = {
        56: "chair",
        57: "couch",
        59: "bed",
        60: "dining_table",
        62: "tv",
        68: "microwave",
        69: "oven",
        71: "sink",
        72: "refrigerator",
    }

    def __init__(self, model_path: Path | None = None) -> None:
        path = model_path or Path(__file__).with_name("models") / "yolox_tiny.onnx"
        self._network = cv2.dnn.readNetFromONNX(str(path))
        grids = []
        strides = []
        for stride in (8, 16, 32):
            size = self._input_size // stride
            y, x = np.meshgrid(np.arange(size), np.arange(size), indexing="ij")
            grids.append(np.stack((x, y), axis=2).reshape(1, -1, 2))
            strides.append(np.full((*grids[-1].shape[:2], 1), stride))
        self._grids = np.concatenate(grids, axis=1).astype(np.float32)
        self._strides = np.concatenate(strides, axis=1).astype(np.float32)

    def detect(self, image: np.ndarray) -> tuple[tuple[str, float], ...]:
        height, width = image.shape[:2]
        ratio = min(self._input_size / height, self._input_size / width)
        resized = cv2.resize(
            image,
            (round(width * ratio), round(height * ratio)),
            interpolation=cv2.INTER_LINEAR,
        )
        canvas = np.full(
            (self._input_size, self._input_size, 3), 114, dtype=np.uint8
        )
        canvas[: resized.shape[0], : resized.shape[1]] = resized
        tensor = np.ascontiguousarray(
            canvas.transpose(2, 0, 1)[None], dtype=np.float32
        )
        self._network.setInput(tensor)
        output = self._network.forward()
        output[..., :2] = (output[..., :2] + self._grids) * self._strides
        output[..., 2:4] = np.exp(output[..., 2:4]) * self._strides
        class_scores = output[0, :, 4:5] * output[0, :, 5:]
        best: dict[str, float] = {}
        for class_id, label in self._classes.items():
            score = float(class_scores[:, class_id].max())
            threshold = 0.32 if label in {"bed", "couch", "dining_table"} else 0.38
            if score >= threshold:
                best[label] = score
        return tuple(sorted(best.items()))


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

    def __init__(
        self,
        *,
        face_detector: FaceDetector | None = None,
        furniture_detector: FurnitureDetector | None = None,
    ) -> None:
        if face_detector is not None:
            self._face_detector = face_detector
        else:
            self._face_detector = cv2.FaceDetectorYN.create(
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
        self._furniture_detector = furniture_detector or YoloFurnitureDetector()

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
                furnishing_objects = self._furniture_detector.detect(bgr)
        except (
            Image.DecompressionBombError,
            cv2.error,
            OSError,
            RuntimeError,
            UnidentifiedImageError,
            ValueError,
        ):
            return ImageAssessment(False, "invalid_image")
        return ImageAssessment(
            True,
            width=width,
            height=height,
            furnishing_objects=furnishing_objects,
        )
