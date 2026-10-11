"""Repeatable real HTTP/DB/Storage checks confined to retained acceptance fixtures.

Does not publish the reserved manual draft. A duplicate receipt may be added once.
Never prints tokens, signed URLs, passwords, or provider credentials.
"""

import json
import os
import sys
import time
from copy import deepcopy
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from environment import ROOT, business_snapshot, guard, save
from sqlalchemy import create_engine, text


def main():
    guard()
    env = json.loads((ROOT / "backend-env.json").read_text())
    assert "127.0.0.1:55322/" in env["DATABASE_URL"]
    keys = json.loads((ROOT / "supabase-secrets.json").read_text())
    assert keys["API_URL"] == "http://127.0.0.1:55321"
    accounts = json.loads((ROOT / "accounts.json").read_text())
    fixtures = json.loads((ROOT / "fixtures.json").read_text())
    tokens = json.loads((ROOT / "role-tokens.json").read_text())
    report = {"started_at": datetime.now(UTC).isoformat(), "checks": []}

    def check(label, value):
        report["checks"].append({"name": label, "passed": bool(value)})
        save(ROOT / "verification.json", report)
        if not value:
            raise AssertionError(label)
        print("PASS " + label, flush=True)

    client = httpx.Client(timeout=45)
    for role in ("owner-a", "owner-b", "tenant"):
        response = client.post(
            keys["API_URL"] + "/auth/v1/token?grant_type=password",
            headers={"apikey": keys["ANON_KEY"]},
            json={key: accounts[role][key] for key in ("email", "password")},
        )
        check(role + " real Auth login", response.status_code == 200)
        tokens[role] = response.json()["access_token"]
    guest = client.post(
        keys["API_URL"] + "/auth/v1/signup",
        headers={"apikey": keys["ANON_KEY"]},
        json={},
    )
    check("real anonymous Auth session", guest.status_code == 200)
    tokens["guest"] = guest.json()["access_token"]

    def api(method, path, role=None, **kwargs):
        headers = kwargs.pop("headers", {})
        if role:
            headers["Authorization"] = "Bearer " + tokens[role]
        return client.request(
            method, "http://127.0.0.1:8100/api/v1" + path, headers=headers, **kwargs
        )

    refs = [
        {"kind": "core", "id": fixtures[key]["media"][0]["id"]}
        for key in (
            "published_a",
            "archived_a",
            "draft_a",
            "inactive_a",
            "unlinked_a",
            "unlinked_b",
        )
    ]
    refs.append({"kind": "staged", "id": fixtures["staged"]["media_id"]})
    refs.append({"kind": "core", "id": str(uuid4())})
    expected = {
        "owner-a": [1, 1, 1, 1, 1, 0, 0, 0],
        "owner-b": [1, 0, 0, 0, 0, 1, 0, 0],
        "tenant": [1, 0, 0, 0, 0, 0, 0, 0],
        "guest": [1, 0, 0, 0, 0, 0, 0, 0],
        "reviewer": [1, 1, 1, 1, 0, 0, 1, 0],
        "collector": [1, 0, 0, 0, 0, 0, 0, 0],
    }
    check(
        "no session cannot request media URLs",
        api("POST", "/media/read-urls", json={"references": refs}).status_code == 401,
    )
    for role, allowed in expected.items():
        response = api("POST", "/media/read-urls", role, json={"references": refs})
        check(
            role + " media permission matrix",
            response.status_code == 200
            and [bool(item["url"]) for item in response.json()["items"]]
            == [bool(x) for x in allowed],
        )
        check(
            role + " URL grants are no-store",
            response.headers.get("cache-control") == "no-store",
        )
        for item in response.json()["items"]:
            if item["url"]:
                check(
                    role + " signed object reads",
                    client.get(item["url"]).status_code == 200,
                )
                lifetime = (
                    datetime.fromisoformat(item["expires_at"].replace("Z", "+00:00"))
                    - datetime.now(UTC)
                ).total_seconds()
                check(role + " grant TTL <= 300 seconds", 0 < lifetime <= 300)

    engine = create_engine(env["DATABASE_URL"])

    def counts():
        with engine.connect() as connection:
            return tuple(
                connection.scalar(text(f"SELECT count(*) FROM {table}"))
                for table in (
                    "properties",
                    "units",
                    "listings",
                    "listing_observations",
                    "listing_media",
                )
            )

    before = counts()
    published = fixtures["published_a"]["payload"]
    replay = api("POST", "/owner-listings", "owner-a", json=published)
    check(
        "exact request replay returns original listing",
        replay.status_code == 200
        and replay.json()["replayed"]
        and replay.json()["listing_id"] == fixtures["published_a"]["listing_id"],
    )
    invalid = deepcopy(published)
    invalid["listing"]["monthly_rent_sgd"] = 0
    check(
        "zero rent rejected",
        api("POST", "/owner-listings", "owner-a", json=invalid).status_code == 422,
    )
    invalid["listing"]["monthly_rent_sgd"] = 3001
    check(
        "changed content same session conflicts",
        api("POST", "/owner-listings", "owner-a", json=invalid).status_code == 409,
    )
    check(
        "Guest cannot publish",
        api("POST", "/owner-listings", "guest", json=published).status_code == 403,
    )
    check(
        "other owner cannot use A's media",
        api("POST", "/owner-listings", "owner-b", json=published).status_code
        in (403, 409, 422),
    )
    duplicate = api(
        "POST", "/owner-listings", "owner-a", json=fixtures["duplicate_a"]["payload"]
    )
    check(
        "same owner duplicate returns existing listing",
        duplicate.status_code == 200
        and duplicate.json()["outcome"] == "duplicate"
        and duplicate.json()["listing_id"] == fixtures["published_a"]["listing_id"],
    )
    archived = api(
        "POST", "/owner-listings", "owner-a", json=fixtures["archived_a"]["payload"]
    )
    check(
        "archived operation replays",
        archived.status_code == 200 and archived.json()["replayed"],
    )
    with engine.connect() as connection:
        check(
            "archived replay does not republish",
            connection.scalar(
                text("SELECT publication_status FROM listings WHERE id=:id"),
                {"id": fixtures["archived_a"]["listing_id"]},
            )
            == "archived",
        )
    check("replay/invalid/duplicate do not add core records", counts() == before)
    search = api("POST", "/listings/search", "guest", json={"require_media": True})
    visible = {item["listing_id"] for item in search.json().get("listings", [])}
    check(
        "Guest search includes published active and excludes draft/archived/inactive",
        search.status_code == 200
        and fixtures["published_a"]["listing_id"] in visible
        and not visible.intersection(
            fixtures[key]["listing_id"]
            for key in ("archived_a", "draft_a", "inactive_a")
        ),
    )
    check(
        "search carries stable IDs without URLs",
        all(
            m.get("media_id") and m.get("url") is None
            for item in search.json()["listings"]
            for m in item["media"]
        ),
    )
    for bucket, path in (
        ("listing-media", fixtures["published_a"]["media"][0]["path"]),
        ("acquisition-staging", fixtures["staged"]["path"]),
    ):
        check(
            bucket + " public URL denied",
            client.get(
                keys["API_URL"] + f"/storage/v1/object/public/{bucket}/{path}"
            ).status_code
            != 200,
        )
        for role in ("guest", "owner-a"):
            headers = {
                "apikey": keys["ANON_KEY"],
                "Authorization": "Bearer " + tokens[role],
            }
            direct = client.get(
                keys["API_URL"] + f"/storage/v1/object/authenticated/{bucket}/{path}",
                headers=headers,
            )
            check(
                bucket + " direct object read denied for " + role,
                direct.status_code != 200,
            )
            listing = client.post(
                keys["API_URL"] + f"/storage/v1/object/list/{bucket}",
                headers=headers,
                json={"prefix": "", "limit": 100},
            )
            check(
                bucket + " direct listing blocked for " + role,
                listing.status_code != 200 or listing.json() == [],
            )
            write = client.post(
                keys["API_URL"] + f"/storage/v1/object/{bucket}/forbidden.png",
                headers=headers | {"Content-Type": "image/png"},
                content=b"not allowed",
            )
            check(
                bucket + " direct write denied for " + role,
                write.status_code not in (200, 201),
            )
    check(
        "legacy /media mount absent",
        client.get("http://127.0.0.1:8100/media/room-1.png").status_code == 404,
    )
    check(
        "unsupported upload rejected",
        api(
            "POST",
            "/listing-media",
            "owner-a",
            headers={
                "Content-Type": "text/plain",
                "X-Filename": "rejected.txt",
                "X-Upload-Session-Id": str(uuid4()),
            },
            content=b"test",
        ).status_code
        == 415,
    )
    os.environ.update(env)
    sys.path.insert(0, str(ROOT / "app/apps/api/src"))
    from api.services.media import storage_client

    storage = storage_client()
    short = storage.create_signed_url(
        bucket="listing-media",
        path=fixtures["published_a"]["media"][0]["path"],
        expires_in=1,
    )
    check("one-second signed URL initially valid", client.get(short).status_code == 200)
    time.sleep(2.1)
    check(
        "expired signed URL rejected by real Storage",
        client.get(short).status_code != 200,
    )
    check(
        "business config hashes and container identities unchanged",
        business_snapshot() == json.loads((ROOT / "business-before.json").read_text()),
    )
    report["finished_at"] = datetime.now(UTC).isoformat()
    report["result"] = "PASS"
    save(ROOT / "verification.json", report)
    print(f"{len(report['checks'])} checks passed; environment retained.")


if __name__ == "__main__":
    os.umask(0o077)
    main()
