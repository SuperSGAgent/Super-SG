"""Explicit operator tool. Dry-run by default; never deletes source or Storage objects."""

import argparse
import json
import os
from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.config import settings
from api.domain.media import MediaError
from api.services.media import storage_client
from api.services.media_migration import (
    apply_migration,
    inventory_owner_orphans,
    plan_migration,
)
from api.storage import StorageError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--ids", nargs="+", type=UUID)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-digest")
    parser.add_argument("--target-storage-url")
    parser.add_argument("--inventory-orphans", action="store_true")
    args = parser.parse_args()
    engine = create_engine(settings.DATABASE_URL)
    if args.inventory_orphans:
        if args.apply:
            parser.error("orphan inventory is read-only")
        with Session(engine) as session:
            print(
                json.dumps(
                    inventory_owner_orphans(
                        session,
                        storage=storage_client(),
                        bucket=settings.LISTING_MEDIA_BUCKET,
                    )
                )
            )
    elif args.apply:
        if (
            not args.root
            or not args.manifest
            or not args.confirm_digest
            or args.target_storage_url != settings.ACQUISITION_STORAGE_URL
        ):
            parser.error(
                "apply requires root, reviewed manifest, confirm-digest and exact target-storage-url"
            )
        results = apply_migration(
            engine,
            root=args.root,
            manifest=json.loads(args.manifest.read_text()),
            approved_digest=args.confirm_digest,
            target_url=args.target_storage_url,
            bucket=settings.LISTING_MEDIA_BUCKET,
            storage=storage_client(),
        )
        print(json.dumps(results))
    else:
        if not args.root or not args.ids or not args.output:
            parser.error(
                "dry-run requires root, explicit ids and a new output manifest path"
            )
        with Session(engine) as session:
            manifest = plan_migration(
                session,
                root=args.root,
                ids=args.ids,
                target_url=settings.ACQUISITION_STORAGE_URL,
                bucket=settings.LISTING_MEDIA_BUCKET,
            )
        with os.fdopen(
            os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
        ) as output:
            output.write(json.dumps(manifest, indent=2) + "\n")
        print(
            json.dumps(
                {
                    "digest": manifest["digest"],
                    "entries": len(manifest["payload"]["entries"]),
                    "mode": "dry-run",
                }
            )
        )
    engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except (MediaError, StorageError) as exc:
        raise SystemExit(exc.code) from None
    except (SQLAlchemyError, OSError, ValueError, TypeError, KeyError):
        raise SystemExit(
            "MEDIA.OPERATION_FAILED: check the explicit target, manifest and configuration"
        ) from None
