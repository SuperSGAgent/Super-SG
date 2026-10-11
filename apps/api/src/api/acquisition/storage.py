"""Compatibility seam for existing acquisition callers using shared Storage transport."""

import httpx  # noqa: F401 — existing transport injection seam

from api.acquisition.domain import AcquisitionError
from api.storage import ObjectStorage  # noqa: F401 — public compatibility interface
from api.storage import SupabaseObjectStorage as SharedStorage


class SupabaseObjectStorage(SharedStorage):
    error_type = AcquisitionError
