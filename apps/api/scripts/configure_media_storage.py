"""Check by default. Apply changes only explicit allowlisted bucket properties."""

import argparse
import json

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from api.config import settings
from api.domain.media import CANONICAL_MIME_TYPES, STAGING_MIME_TYPES, MediaError
from api.services.media import storage_client
from api.storage import StorageError


def configuration_report(storage, engine) -> dict:
    issues = []
    buckets = {
        settings.LISTING_MEDIA_BUCKET: (50 * 1024 * 1024, CANONICAL_MIME_TYPES),
        settings.ACQUISITION_STAGING_BUCKET: (20 * 1024 * 1024, STAGING_MIME_TYPES),
    }
    for name, (size, types) in buckets.items():
        info = storage.bucket_info(name)
        if (
            info.get("public") is not False
            or info.get("file_size_limit") != size
            or set(info.get("allowed_mime_types") or []) != set(types)
        ):
            issues.append({"bucket": name, "code": "BUCKET.CONFIG_MISMATCH"})
    # Conservative: do not attempt to prove arbitrary RLS expressions safe or rewrite policies.
    with engine.connect() as connection:
        present = connection.scalar(
            text("SELECT to_regclass('storage.objects') IS NOT NULL")
        )
        rls_enabled = connection.scalar(
            text(
                "SELECT relrowsecurity FROM pg_class WHERE oid=to_regclass('storage.objects')"
            )
        )
        bypass = connection.scalar(
            text(
                "SELECT count(*) FROM pg_roles WHERE rolname IN ('anon','authenticated') AND (rolsuper OR rolbypassrls)"
            )
        )
        policies = connection.scalar(
            text(
                "SELECT count(*) FROM pg_policies WHERE schemaname='storage' AND tablename='objects' AND permissive='PERMISSIVE' AND roles && ARRAY['public','anon','authenticated']::name[]"
            )
        )
    if not present or not rls_enabled or bypass or policies:
        issues.append({"code": "STORAGE.DIRECT_ACCESS_POLICY_REVIEW_REQUIRED"})
    return {
        "result": "FAIL" if issues else "PASS",
        "issues": issues,
        "direct_client_probe": "Also run isolated anon/authenticated object operations before cutover; this report is not a live access-test attestation.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--target-storage-url")
    parser.add_argument("--confirm-buckets", nargs=2)
    args = parser.parse_args()
    storage = storage_client()
    if args.apply:
        names = {settings.LISTING_MEDIA_BUCKET, settings.ACQUISITION_STAGING_BUCKET}
        if (
            len(names) != 2
            or args.target_storage_url != settings.ACQUISITION_STORAGE_URL
            or set(args.confirm_buckets or []) != names
        ):
            parser.error(
                "apply requires exact target-storage-url and both configured bucket names"
            )
        storage.configure_private_bucket(
            settings.LISTING_MEDIA_BUCKET,
            max_bytes=50 * 1024 * 1024,
            mime_types=CANONICAL_MIME_TYPES,
        )
        storage.configure_private_bucket(
            settings.ACQUISITION_STAGING_BUCKET,
            max_bytes=20 * 1024 * 1024,
            mime_types=STAGING_MIME_TYPES,
        )
    engine = create_engine(settings.DATABASE_URL)
    report = configuration_report(storage, engine)
    engine.dispose()
    print(json.dumps(report))
    raise SystemExit(0 if report["result"] == "PASS" else 1)


if __name__ == "__main__":
    try:
        main()
    except (MediaError, StorageError) as exc:
        raise SystemExit(exc.code) from None
    except (SQLAlchemyError, OSError, ValueError, TypeError, KeyError):
        raise SystemExit(
            "MEDIA.OPERATION_FAILED: check the explicit target, manifest and configuration"
        ) from None
