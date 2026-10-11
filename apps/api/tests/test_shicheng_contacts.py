from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_acquisition_acceptance import (
    _FixtureExecutor,
    _job,
    _MemoryRepository,
    _MemoryStorage,
)

from api.acquisition import routes
from api.acquisition.adapters.shichengzufang import ShichengzufangAdapter
from api.acquisition.domain import ContactData
from api.acquisition.service import AcquisitionRunner
from api.acquisition.shicheng_contacts import redact_contacts
from api.security.auth import AuthenticatedPrincipal, verify_access_token

HTML = (
    Path(__file__).parent / "fixtures/acquisition/shichengzufang_contacts.html"
).read_text()


def extract(html=HTML):
    return ShichengzufangAdapter().extract(
        html, "https://www.shichengzufang.com/100001"
    )


def test_current_card_extracts_distinct_contacts_and_excludes_related_ads():
    detail = extract()
    assert detail.contact == ContactData(
        phone="+6590000222", whatsapp="+6590000111", wechat="fixture_owner_034"
    )
    public = str(detail.model_dump(exclude={"contact", "images"}))
    for value in (
        "90000222",
        "9000 0111",
        "fixture_owner_034",
        "another_owner",
        "wrong_owner",
    ):
        assert value not in public
    assert "furnished" in public


def test_missing_contacts_stay_empty_instead_of_borrowing_recommendations():
    detail = extract(
        HTML.replace(
            'class="card node-details-card"', 'class="recommendations"'
        ).replace(
            '<div class="node-content-body">',
            '<div class="node-details-card"></div><div class="node-content-body">',
        )
    )
    assert detail.contact == ContactData()


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://wa.me/%2B6590000111?text=other", "+6590000111"),
        ("https://api.whatsapp.com/send?phone=6590000111&text=hi", "+6590000111"),
        ("https://wa.me.evil.example/6590000111", None),
        ("https://wa.me/not-a-number", None),
    ],
)
def test_whatsapp_reads_only_a_valid_allowlisted_link_target(url, expected):
    detail = extract(HTML.replace("https://wa.me/6590000111?text=hello", url))
    assert detail.contact.whatsapp == expected
    assert detail.contact.phone == "+6590000222"


def test_contacts_are_redacted_before_fact_or_model_context():
    private = ContactData(name="Fixture Owner", wechat="fixture_owner")
    value = "Fixture Owner, 微信:fixture_owner, +65 9000 0222, https://wa.me/6590000111"
    assert redact_contacts(value, private).count("[contact removed]") == 4


@pytest.mark.parametrize("matches", [True, False])
def test_contact_or_parser_change_cannot_take_unchanged_shortcut(matches):
    executor = _FixtureExecutor()
    detail = (
        ShichengzufangAdapter()
        .extract(
            executor.fetch("https://www.shichengzufang.com/house/SG-1001.html").text,
            "https://www.shichengzufang.com/house/SG-1001.html",
        )
        .model_copy(update={"images": ()})
    )

    class Repository(_MemoryRepository):
        touched = False

        def latest_payload(self, *_):
            return detail.model_dump(mode="json", exclude={"contact", "images"})

        def latest_media_objects(self, *_):
            return {}

        def contact_snapshot_matches(self, source, external, parser, contact):
            assert parser == ShichengzufangAdapter.parser_version
            assert contact == detail.contact
            return matches

        def touch_unchanged_item(self, **_):
            self.touched = True
            return "item-1"

    class Adapter(ShichengzufangAdapter):
        def extract(self, *_):
            return detail

    repository = Repository()
    AcquisitionRunner(
        repository,
        Adapter(),
        executor,
        _MemoryStorage(),
        bucket="acquisition-staging",
        lease_seconds=60,
        sleep=lambda _: None,
    ).execute(_job())
    assert repository.touched == matches
    assert len(repository.accepted) == (0 if matches else 1)
    assert not any("contact" in str(payload) for _, payload in repository.events)


@pytest.mark.parametrize(
    "permissions,status",
    [
        ([], 403),
        (["listing:review"], 403),
        (["admin:data"], 403),
        (["listing:acquire"], 200),
    ],
)
def test_contacts_require_acquisition_permission_and_do_not_cache(permissions, status):
    app = FastAPI()
    app.include_router(routes.router)
    item, revision = str(uuid4()), str(uuid4())
    calls = []

    def read(item_id, revision_id):
        calls.append((item_id, revision_id))
        return {
            "item_id": item_id,
            "revision_id": revision_id,
            "parser_version": "shichengzufang-html-v6",
            "contact": extract().contact,
        }

    app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(
        "fixture", {"permissions": permissions}
    )
    app.dependency_overrides[routes._repository] = lambda: SimpleNamespace(
        revision_contacts=read
    )
    with TestClient(app) as client:
        response = client.get(
            f"/api/v1/acquisition/items/{item}/contacts",
            params={"revision_id": revision},
        )
    assert response.status_code == status
    assert bool(calls) == (status == 200)
    if status == 200:
        assert response.headers["cache-control"] == "private, no-store"
        assert response.json()["contact"]["wechat"] == "fixture_owner_034"


def test_unknown_revision_returns_404_and_missing_auth_is_rejected():
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes._repository] = lambda: SimpleNamespace(
        revision_contacts=lambda *_: None
    )
    path = f"/api/v1/acquisition/items/{uuid4()}/contacts?revision_id={uuid4()}"
    with TestClient(app) as client:
        assert client.get(path).status_code in (401, 403)
        app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(
            "fixture", {"permissions": ["listing:acquire"]}
        )
        assert client.get(path).status_code == 404
