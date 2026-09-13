from __future__ import annotations

import inspect
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import zxingcpp
from PIL import Image

from api.acquisition.adapters.shichengzufang import ShichengzufangAdapter
from api.acquisition.domain import (
    ClaimedJob,
    DiscoveryPage,
    FetchResponse,
    ImageReference,
    JobParameters,
    ListingDetail,
    SourceSnapshot,
)
from api.acquisition.media_filter import ListingImageFilter
from api.acquisition.repository import AcquisitionRepository
from api.acquisition.service import AcquisitionRunner, visual_furnishing_evidence


def _image_bytes(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "gray").save(buffer, format="PNG")
    return buffer.getvalue()


def test_filter_keeps_listing_sized_photos() -> None:
    result = ListingImageFilter().inspect(_image_bytes(1000, 750))

    assert result.accepted is True
    assert (result.width, result.height) == (1000, 750)


def test_filter_rejects_source_assets_thumbnails_and_small_images() -> None:
    image_filter = ListingImageFilter()

    assert (
        image_filter.preflight("https://www.shichengzufang.com/logo.png").reason
        == "source_asset"
    )
    assert (
        image_filter.preflight(
            "https://www.shichengzufang.com/img/app.models.Image/1/120x90/0.avif"
        ).reason
        == "thumbnail"
    )
    assert image_filter.inspect(_image_bytes(120, 90)).reason == "too_small"


def test_filter_rejects_qr_codes_without_recording_the_payload() -> None:
    barcode = zxingcpp.create_barcode(
        "private-contact-value", zxingcpp.BarcodeFormat.QRCode
    )
    image = Image.fromarray(barcode.to_image(scale=10)).convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    result = ListingImageFilter().inspect(buffer.getvalue())

    assert result.accepted is False
    assert result.reason == "machine_code"


def test_filter_rejects_images_with_a_confident_face_detection() -> None:
    class FaceDetector:
        def setInputSize(self, _input_size):
            return None

        def detect(self, _image):
            return 1, [[120, 80, 180, 180, 0, 0, 0, 0, 0.95]]

    result = ListingImageFilter(face_detector=FaceDetector()).inspect(
        _image_bytes(1000, 750)
    )

    assert result.accepted is False
    assert result.reason == "face_detected"
    assert (result.width, result.height) == (1000, 750)


def test_filter_ignores_tiny_face_detections_in_screenshot_chrome() -> None:
    class FaceDetector:
        def setInputSize(self, _input_size):
            return None

        def detect(self, _image):
            return 1, [[950, 700, 10, 10, 0, 0, 0, 0, 0.99]]

    result = ListingImageFilter(face_detector=FaceDetector()).inspect(
        _image_bytes(1000, 750)
    )

    assert result.accepted is True


def test_filter_returns_furniture_objects_as_supporting_evidence() -> None:
    class FaceDetector:
        def setInputSize(self, _input_size):
            return None

        def detect(self, _image):
            return 1, None

    class FurnitureDetector:
        def detect(self, _image):
            return (("bed", 0.87), ("chair", 0.61))

    result = ListingImageFilter(
        face_detector=FaceDetector(), furniture_detector=FurnitureDetector()
    ).inspect(_image_bytes(1000, 750))

    assert result.accepted is True
    assert result.furnishing_objects == (("bed", 0.87), ("chair", 0.61))
    assert visual_furnishing_evidence(dict(result.furnishing_objects)) == {
        "source": "photo_inference",
        "provider": "local_yolox",
        "model": "yolox_tiny_coco",
        "inference_kind": "furnishing_support",
        "confidence": 0.87,
        "value": "furnished",
        "detected_objects": ["bed", "chair"],
    }


def test_visual_furnishing_needs_strong_or_multiple_supporting_objects() -> None:
    assert visual_furnishing_evidence({"chair": 0.91}) is None
    assert visual_furnishing_evidence({"chair": 0.7, "tv": 0.6}) is not None


def test_adapter_only_extracts_listing_media_from_page_chrome() -> None:
    detail = ShichengzufangAdapter().extract(
        """
        <html><head><script type="application/ld+json">
        {"sku":"SG-1","name":"Room","address":"Kent Ridge"}
        </script></head><body>
        <img src="/logo.png"><img src="/imgdef/install-ios.webp">
        <img class="lazyimage" src="/img/app.models.Image/1/120x90/0.avif">
        <img class="card-img-top" src="/images/image/35/351879.avif">
        </body></html>
        """,
        "https://www.shichengzufang.com/house/SG-1.html",
    )

    assert [image.url for image in detail.images] == [
        "https://www.shichengzufang.com/images/image/35/351879.avif"
    ]


def test_runner_records_filtered_media_without_staging_it() -> None:
    room = _image_bytes(1000, 750)
    barcode = zxingcpp.create_barcode("contact", zxingcpp.BarcodeFormat.QRCode)
    qr_image = Image.fromarray(barcode.to_image(scale=10)).convert("RGB")
    qr_buffer = io.BytesIO()
    qr_image.save(qr_buffer, format="PNG")
    responses = {
        "https://www.shichengzufang.com/": FetchResponse(
            "https://www.shichengzufang.com/", 200, b"index", "text/html"
        ),
        "https://www.shichengzufang.com/house/1": FetchResponse(
            "https://www.shichengzufang.com/house/1", 200, b"detail", "text/html"
        ),
        "https://www.shichengzufang.com/images/room.png": FetchResponse(
            "https://www.shichengzufang.com/images/room.png", 200, room, "image/png"
        ),
        "https://www.shichengzufang.com/images/code.png": FetchResponse(
            "https://www.shichengzufang.com/images/code.png",
            200,
            qr_buffer.getvalue(),
            "image/png",
        ),
    }

    class Adapter:
        parser_version = "parser-v1"

        def validate_snapshot(self, _snapshot):
            return None

        def validate_url(self, url):
            return url

        def discover(self, _html, _url):
            return DiscoveryPage(
                listing_urls=("https://www.shichengzufang.com/house/1",)
            )

        def extract(self, _html, detail_url):
            return ListingDetail(
                external_id="1",
                source_url=detail_url,
                title="Room",
                address="Kent Ridge",
                images=(
                    ImageReference(
                        url="https://www.shichengzufang.com/logo.png", position=0
                    ),
                    ImageReference(
                        url="https://www.shichengzufang.com/images/room.png",
                        position=1,
                    ),
                    ImageReference(
                        url="https://www.shichengzufang.com/images/code.png",
                        position=2,
                    ),
                ),
            )

    class Repository:
        def __init__(self):
            self.checkpoints = []
            self.events = []
            self.accepted = None

        def latest_payload(self, *_args):
            return None

        def accept_revision(self, **values):
            self.accepted = values
            return "item-1", True

        def heartbeat(self, _job, _worker, _lease, checkpoint):
            self.checkpoints.append(dict(checkpoint))
            return True

        def add_event(self, _job, event_type, payload):
            self.events.append((event_type, payload))

        def transition(self, *_args):
            return None

        def commit(self):
            return None

        def rollback(self):
            return None

    class Storage:
        def put(self, **values):
            return SimpleNamespace(
                bucket=values["bucket"],
                path=values["path"],
                sha256="stored",
                byte_size=len(values["content"]),
                content_type=values["content_type"],
            )

    now = datetime.now(UTC)
    repository = Repository()
    AcquisitionRunner(
        repository,
        Adapter(),
        SimpleNamespace(fetch=lambda url: responses[url]),
        Storage(),
        bucket="staging",
        lease_seconds=60,
        sleep=lambda _seconds: None,
    ).execute(
        ClaimedJob(
            id="job-1",
            source_id="source-1",
            snapshot=SourceSnapshot(
                adapter_version="1.1.0",
                parser_version="parser-v1",
                start_url="https://www.shichengzufang.com/",
            ),
            parameters=JobParameters(
                item_limit=10, page_limit=1, request_interval_ms=250
            ),
            checkpoint={},
            lease_owner="worker-1",
            lease_expires_at=now + timedelta(minutes=1),
        )
    )

    assert len(repository.accepted["media"]) == 1
    assert repository.checkpoints[-1]["media_kept_count"] == 1
    assert repository.checkpoints[-1]["media_filtered_count"] == 2
    assert repository.checkpoints[-1]["media_filter_reasons"] == {
        "machine_code": 1,
        "source_asset": 1,
    }
    assert [event for event, _payload in repository.events].count("media.filtered") == 1


def test_filtered_historical_media_is_excluded_from_review_and_promotion() -> None:
    code = "\n".join(
        line.strip()
        for line in inspect.getsource(AcquisitionRepository).splitlines()
    )

    assert code.count("status<>'filtered'") == 2


def test_media_filter_status_migration_extends_the_active_chain() -> None:
    migration = (
        Path(__file__).parents[1]
        / "alembic/versions/20260912_0015_acquisition_media_filter.py"
    ).read_text()

    assert 'down_revision: str | None = "20260911_0014"' in migration
    assert "'filtered'" in migration
