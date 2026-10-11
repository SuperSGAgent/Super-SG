"""Synthetic acceptance fixtures using the existing storage and intake services."""

import json
import os
import sys
from datetime import UTC, datetime
from uuid import UUID, uuid4

from environment import ROOT, guard, save


def main():
    guard()
    if (ROOT / "fixtures.json").exists():
        raise SystemExit(
            "Fixtures already exist; refusing to replace user acceptance data"
        )
    env = json.loads((ROOT / "backend-env.json").read_text())
    assert "127.0.0.1:55322/" in env["DATABASE_URL"]
    os.environ.update(env)
    sys.path.insert(0, str(ROOT / "app/apps/api/src"))
    from api.acquisition.repository import AcquisitionRepository
    from api.domain.owner_listing import FinalizeRequest
    from api.domain.user_tasks import UserTaskCreate
    from api.persistence.models import Listing
    from api.persistence.session import SessionFactory
    from api.services.media import storage_client, store_upload
    from api.services.owner_listings import publish_owner_listing
    from api.services.user_tasks import UserTaskService
    from sqlalchemy import text

    accounts = json.loads((ROOT / "accounts.json").read_text())
    fixtures = {}
    with SessionFactory() as session:
        if session.scalar(text("SELECT count(*) FROM listings")):
            raise SystemExit(
                "Core data already exists; refusing to seed over a partial or used environment"
            )

    def fixture(
        key, role, title, rent, files, publication=None, active=True, draft=None
    ):
        upload_id = uuid4()
        listing = draft or {
            "title": title,
            "address": f"{title}, Singapore TEST ONLY",
            "monthly_rent_sgd": rent,
            "rental_mode": "whole_unit",
            "property_type": "apartment",
            "bedrooms": 2,
            "description": "Synthetic acceptance fixture. Not a real rental offer.",
        }
        with SessionFactory.begin() as session:
            media = []
            for filename in files:
                asset = store_upload(
                    session,
                    owner=accounts[role]["id"],
                    upload_session_id=upload_id,
                    content=(ROOT / "fixtures" / filename).read_bytes(),
                    content_type="video/mp4"
                    if filename.endswith("mp4")
                    else "image/png",
                    filename=filename,
                    analysis="Synthetic acceptance fixture",
                )
                media.append(
                    {
                        "id": str(asset.id),
                        "type": asset.media_type,
                        "name": filename,
                        "analysis": asset.analysis,
                        "path": asset.storage_path,
                    }
                )
            payload = {
                "upload_session_id": str(upload_id),
                "media_ids": [m["id"] for m in media],
                "listing": listing,
            }
            result = None
            if publication:
                result = publish_owner_listing(
                    session,
                    owner=accounts[role]["id"],
                    request=FinalizeRequest.model_validate(payload),
                    source_id=env["CONVERSATIONAL_INTAKE_SOURCE_ID"],
                )
                row = session.get(Listing, result.listing_id)
                row.publication_status = publication
                row.status = "active" if active else "unavailable"
            fixtures[key] = {
                "owner": role,
                "payload": payload,
                "media": media,
                "listing_id": str(result.listing_id) if result else None,
            }
            if not publication:
                state = {
                    "messages": [
                        {
                            "role": "assistant",
                            "content": "验收样本已准备好。可预览图片视频，点击确认发布；样本不是真实出租信息。",
                        }
                    ],
                    "input": "",
                    "media": [
                        {k: v for k, v in m.items() if k != "path"} for m in media
                    ],
                    "draft": listing,
                    "ready": True,
                    "result": None,
                    "uploadSessionId": str(upload_id),
                }
                task = UserTaskService(session).create(
                    accounts[role]["id"],
                    UserTaskCreate(task_type="list_property", title=title, state=state),
                )
                fixtures[key]["task_id"] = str(task.id)

    fixture(
        "published_a",
        "owner-a",
        "TEST A - Published image and video",
        2800,
        ["room-1.png", "room-tour.mp4"],
        "published",
    )
    fixture(
        "published_b",
        "owner-b",
        "TEST B - Published apartment",
        1800,
        ["room-2.png"],
        "published",
    )
    fixture(
        "archived_a", "owner-a", "TEST A - Archived", 2200, ["room-1.png"], "archived"
    )
    fixture("draft_a", "owner-a", "TEST A - Admin draft", 2300, ["room-3.png"], "draft")
    fixture(
        "inactive_a",
        "owner-a",
        "TEST A - Unavailable",
        2400,
        ["room-1.png"],
        "published",
        False,
    )
    fixture(
        "unlinked_b",
        "owner-b",
        "TEST B - Private unfinished upload",
        1900,
        ["room-2.png"],
    )
    fixture(
        "duplicate_a",
        "owner-a",
        "验收：完全重复投稿",
        2800,
        ["room-1.png", "room-tour.mp4"],
        draft=fixtures["published_a"]["payload"]["listing"],
    )
    fixture(
        "unlinked_a",
        "owner-a",
        "验收：待发布图片视频房源",
        2600,
        ["room-1.png", "room-tour.mp4"],
    )

    storage = storage_client()
    raw = storage.put(
        bucket=env["ACQUISITION_STAGING_BUCKET"],
        path="acceptance/staged/raw.html",
        content=b"<html><body>Synthetic acceptance listing, no real source.</body></html>",
        content_type="text/html",
    )
    photo = storage.put(
        bucket=env["ACQUISITION_STAGING_BUCKET"],
        path="acceptance/staged/room.png",
        content=(ROOT / "fixtures/room-3.png").read_bytes(),
        content_type="image/png",
    )
    with SessionFactory.begin() as session:
        # Offline fixture records only: the source is disabled and no worker is started.
        source, job = uuid4(), uuid4()
        session.execute(
            text(
                "INSERT INTO acquisition_sources(id,name,adapter_key,allowed_domain,enabled) VALUES (:id,'ACCEPTANCE offline fixture','acceptance_fixture','acceptance.invalid',false)"
            ),
            {"id": source},
        )
        session.execute(
            text(
                "INSERT INTO acquisition_jobs(id,source_id,requested_by,status,source_snapshot,parameters) VALUES (:id,:source,'acceptance-seed','completed','{}','{}')"
            ),
            {"id": job, "source": source},
        )
        item, _ = AcquisitionRepository(session).accept_revision(
            job_id=str(job),
            source_id=str(source),
            external_id="acceptance-staged-001",
            source_url="https://acceptance.invalid/listing/001",
            observed_at=datetime.now(UTC),
            raw=raw,
            parser_version="acceptance-fixture-v1",
            parsed_payload={
                "title": "TEST - Offline staged image",
                "address": "TEST staged apartment Singapore",
                "monthly_rent_sgd": 2100,
                "bedrooms": 2,
                "rental_mode": "whole_unit",
            },
            diff={},
            media=[("https://acceptance.invalid/room.png", 0, photo)],
            contact_payload=None,
        )
        media_id = session.scalar(
            text(
                "SELECT id FROM acquisition_media WHERE revision_id=(SELECT latest_revision_id FROM acquisition_items WHERE id=:id)"
            ),
            {"id": UUID(item)},
        )
        fixtures["staged"] = {
            "item_id": item,
            "media_id": str(media_id),
            "path": photo.path,
            "raw_path": raw.path,
        }
    save(ROOT / "fixtures.json", fixtures)
    print(
        "Prepared 5 core listings, 3 owner drafts, and 1 offline staged item; no external acquisition."
    )


if __name__ == "__main__":
    os.umask(0o077)
    main()
