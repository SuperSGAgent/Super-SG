import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from acquisition import validate_environment


def settings():
    return {
        "APP_ENV": "test",
        "DATABASE_URL": "postgresql+psycopg://postgres:test@127.0.0.1:55322/postgres",
        "ACQUISITION_STORAGE_URL": "http://127.0.0.1:55321",
        "ACQUISITION_STAGING_BUCKET": "acquisition-staging",
        "LISTING_MEDIA_BUCKET": "listing-media",
        "ACQUISITION_STORAGE_SERVICE_KEY": "test-only-service-credential",
    }


def keys():
    return {
        "API_URL": "http://127.0.0.1:55321",
        "SERVICE_ROLE_KEY": "test-only-service-credential",
    }


def test_acceptance_environment_allowed():
    validate_environment(settings(), keys())


@pytest.mark.parametrize(
    "key,value",
    [
        ("DATABASE_URL", "postgresql://postgres:test@127.0.0.1:54322/postgres"),
        (
            "DATABASE_URL",
            "postgresql://postgres:test@127.0.0.1:55322/spec014_review_uat",
        ),
        ("DATABASE_URL", "postgresql://postgres:test@example.com:55322/postgres"),
        ("ACQUISITION_STORAGE_URL", "http://127.0.0.1:54321"),
        ("ACQUISITION_STAGING_BUCKET", "acquisition-review-uat"),
        ("LISTING_MEDIA_BUCKET", "different-bucket"),
        ("ACQUISITION_STORAGE_SERVICE_KEY", "business-credential"),
        ("APP_ENV", "production"),
    ],
)
def test_business_or_unknown_targets_refused(key, value):
    with pytest.raises(SystemExit):
        validate_environment(settings() | {key: value}, keys())


def test_credential_file_must_also_target_acceptance():
    with pytest.raises(SystemExit):
        validate_environment(settings(), keys() | {"API_URL": "http://127.0.0.1:54321"})
