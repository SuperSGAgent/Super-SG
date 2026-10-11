"""Actual immutable revision/contact storage in an explicitly disposable database."""

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_owner_listing_postgres import engine as migrated_engine
from test_shicheng_contacts import extract

from api.acquisition.domain import (
    ContactData,
    JobParameters,
    SourceSnapshot,
    StoredObject,
)
from api.acquisition.repository import AcquisitionRepository


@pytest.fixture(scope="module")
def engine():
    url = make_url(os.environ["TEST_DATABASE_URL"])
    validate_test_database(url, os.environ)
    yield from migrated_engine.__wrapped__()


def validate_test_database(url, environ):
    # CI's PostgreSQL service is disposable; local runs retain the stricter
    # acceptance port/name guard. Both paths still use a unique migrated schema.
    local = url.port == 55322 and url.database.startswith("acceptance_contacts_tests_")
    github_service = (
        environ.get("GITHUB_ACTIONS") == "true"
        and environ.get("CI") == "true"
        and url.port == 5432
        and url.database == "postgres"
        and url.username == "postgres"
    )
    assert url.host == "127.0.0.1" and (local or github_service)


@pytest.mark.parametrize(
    "url,environ,allowed",
    [
        (
            "postgresql://fixture@127.0.0.1:55322/acceptance_contacts_tests_unit",
            {},
            True,
        ),
        (
            "postgresql://postgres@127.0.0.1:5432/postgres",
            {"CI": "true", "GITHUB_ACTIONS": "true"},
            True,
        ),
        ("postgresql://postgres@127.0.0.1:5432/postgres", {}, False),
        (
            "postgresql://postgres@127.0.0.1:54322/postgres",
            {"CI": "true", "GITHUB_ACTIONS": "true"},
            False,
        ),
        ("postgresql://fixture@127.0.0.1:55322/postgres", {}, False),
        (
            "postgresql://postgres@business.example:5432/postgres",
            {"CI": "true", "GITHUB_ACTIONS": "true"},
            False,
        ),
    ],
)
def test_database_guard(url, environ, allowed):
    if allowed:
        validate_test_database(make_url(url), environ)
    else:
        with pytest.raises(AssertionError):
            validate_test_database(make_url(url), environ)


def test_contacts_versioned_idempotent_restricted_and_never_in_public_projection(
    engine,
):
    detail = extract()
    with Session(engine) as session, session.begin():
        repository = AcquisitionRepository(session)
        source = repository.create_source(
            name="Contact test " + uuid4().hex,
            adapter_key="shichengzufang",
            allowed_domain="www.shichengzufang.com",
            configuration={"parserVersion": "shichengzufang-html-v6"},
            enabled=True,
        )
        job = repository.create_job(
            source_id=source["id"],
            requested_by="fixture",
            snapshot=SourceSnapshot(
                adapter_version="1.1.0",
                parser_version="shichengzufang-html-v6",
                start_url="https://www.shichengzufang.com/",
            ),
            parameters=JobParameters(request_interval_ms=250),
        )
        payload = detail.model_dump(mode="json", exclude={"contact", "images"})

        def accept(parser, contact, digest="a" * 64):
            return repository.accept_revision(
                job_id=job["id"],
                source_id=source["id"],
                external_id=detail.external_id,
                source_url=detail.source_url,
                observed_at=datetime.now(UTC),
                raw=StoredObject(
                    "acquisition-staging", f"raw/{digest}.html", digest, 10, "text/html"
                ),
                parser_version=parser,
                parsed_payload=payload,
                diff={},
                media=[],
                contact_payload=contact.model_dump(),
            )

        old = ContactData(
            phone="WhatsApp", whatsapp="WhatsApp", wechat="unrelated_owner"
        )
        item, created = accept("shichengzufang-html-v5", old)
        old_revision = repository.latest_revision_id(item)
        assert created
        assert not repository.contact_snapshot_matches(
            source["id"], detail.external_id, "shichengzufang-html-v6", detail.contact
        )
        assert accept("shichengzufang-html-v6", detail.contact) == (item, True)
        current = repository.latest_revision_id(item)
        assert current != old_revision
        assert (
            repository.revision_contacts(item, old_revision)["contact"]
            == old.model_dump()
        )
        assert (
            repository.revision_contacts(item, current)["contact"]
            == detail.contact.model_dump()
        )
        assert repository.revision_contacts(str(uuid4()), current) is None
        assert repository.contact_snapshot_matches(
            source["id"], detail.external_id, "shichengzufang-html-v6", detail.contact
        )
        assert accept("shichengzufang-html-v6", detail.contact) == (item, False)
        changed = detail.contact.model_copy(update={"phone": "+6590000333"})
        assert not repository.contact_snapshot_matches(
            source["id"], detail.external_id, "shichengzufang-html-v6", changed
        )
        assert accept("shichengzufang-html-v6", changed, "b" * 64) == (item, True)
        assert not repository.contact_snapshot_matches(
            source["id"], detail.external_id, "shichengzufang-html-v6", ContactData()
        )
        assert accept("shichengzufang-html-v6", ContactData(), "c" * 64) == (item, True)
        assert (
            repository.revision_contacts(item, repository.latest_revision_id(item))[
                "contact"
            ]
            == {}
        )
        assert repository.contact_snapshot_matches(
            source["id"], detail.external_id, "shichengzufang-html-v6", ContactData()
        )
        assert session.scalar(text("SELECT count(*) FROM acquisition_contacts")) == 3
        assert session.scalar(text("SELECT count(*) FROM acquisition_revisions")) == 4
        public = str(repository.list_items())
        for private in ("90000222", "90000333", "fixture_owner_034", "unrelated_owner"):
            assert private not in public
        with pytest.raises(DBAPIError), session.begin_nested():
            session.execute(
                text("UPDATE acquisition_contacts SET contact_payload='{}'::jsonb")
            )
