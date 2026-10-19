"""SPEC-034 behavior against actual PostgreSQL; no live schema is used."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from api.config import settings
from api.domain.normalization import normalize_fields
from api.domain.owner_listing import FinalizeRequest, OwnerIntakeError
from api.domain.screening import CriterionKind, ScreeningCriterion
from api.domain.search import ListingSearchRequest
from api.main import app
from api.persistence.models import (
    Listing,
    ListingMedia,
    ListingObservation,
    ListingSource,
    OwnerListingSubmission,
    Property,
    Unit,
)
from api.persistence.owner_listings import OwnerListingRepository
from api.routes import owner_listing
from api.security.auth import AuthenticatedPrincipal, authorize_listing_intake
from api.services import owner_listings
from api.services.owner_listings import publish_owner_listing
from api.services.search import search_listings


@pytest.fixture(scope="module")
def engine():
    # Explicit test URL only: never default to the application's DATABASE_URL.
    url = os.environ["TEST_DATABASE_URL"]
    admin = create_engine(url)
    schema = "spec034_test_" + uuid4().hex
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    db = create_engine(
        url,
        connect_args={
            "options": f"-csearch_path={schema} -clock_timeout=10000 -cstatement_timeout=30000"
        },
    )
    try:
        script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
        migrations = list(
            reversed(list(script.walk_revisions(base="base", head="20261019_0037")))
        )
        with db.begin() as connection:
            assert connection.scalar(text("SELECT current_schema()")) == schema
            with Operations.context(MigrationContext.configure(connection)):
                for migration in migrations:
                    migration.module.upgrade()
        yield db
    finally:
        db.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def case(engine):
    source, owner = uuid4(), "owner-" + uuid4().hex
    with Session(engine) as session, session.begin():
        session.add(ListingSource(id=source, name="Owner test", source_type="manual"))
    return SimpleNamespace(engine=engine, source=source, owner=owner)


def request_for(case, *, hashes=("a" * 64,), media_type="image", owner=None, **changes):
    upload = uuid4()
    ids = [uuid4() for _ in hashes]
    with Session(case.engine) as session, session.begin():
        for media_id, sha in zip(ids, hashes, strict=True):
            session.add(
                ListingMedia(
                    id=media_id,
                    upload_session_id=upload,
                    uploader_user_id=owner or case.owner,
                    media_type=media_type,
                    content_type="image/png",
                    original_filename="test.png",
                    storage_backend="local_dev",
                    storage_bucket="listing-media",
                    storage_path=str(media_id),
                    sha256=sha,
                    byte_size=24,
                )
            )
    return FinalizeRequest(
        upload_session_id=upload,
        media_ids=ids,
        listing={
            "address": "18 Example Road #02-11",
            "monthly_rent_sgd": "2400",
            "rental_mode": "whole_unit",
            **changes,
        },
    )


def publish(case, request):
    with Session(case.engine) as session, session.begin():
        return publish_owner_listing(
            session, owner=case.owner, request=request, source_id=str(case.source)
        )


def counts(engine):
    with Session(engine) as session:
        return tuple(
            session.scalar(select(func.count()).select_from(model))
            for model in (
                Property,
                Unit,
                Listing,
                ListingObservation,
                OwnerListingSubmission,
            )
        )


@pytest.mark.parametrize("mode", ["whole_unit", "shared"])
def test_created_listing_preserves_normalized_facts_publication_media_and_search(
    case, mode
):
    request = request_for(
        case,
        hashes=("b" * 64, "a" * 64),
        rental_mode=mode,
        lease_term="12 months",
        bedrooms=2,
        bathrooms="1.5",
        area_sqft="800.25",
    )
    response = publish(case, request)
    assert response.outcome == "created" and not response.replayed
    with Session(case.engine) as session:
        listing = session.get(Listing, response.listing_id)
        observation = session.scalar(
            select(ListingObservation).where(
                ListingObservation.listing_id == listing.id
            )
        )
        assert listing.listing_type == ("room" if mode == "shared" else "whole_unit")
        assert listing.status == observation.status == "active"
        assert listing.publication_status == "published"
        assert listing.published_by == case.owner and listing.published_at
        assert observation.lease_term == "12 months"
        assert observation.source_provenance == "user_provided"
        assert observation.normalization_rule_set_version == "spec-002-v1"
        assert (
            observation.normalization_metadata["fields"]["monthly_rent_sgd"]["status"]
            == "PRESENT"
        )
        media = session.scalars(
            select(ListingMedia)
            .where(ListingMedia.listing_id == listing.id)
            .order_by(ListingMedia.position)
        ).all()
        assert [item.id for item in media] == request.media_ids
        results = search_listings(
            session,
            ListingSearchRequest(
                criteria=(), locations=("18 Example Road",), limit=100
            ),
        )
        assert any(item.listing_id == listing.id for item in results.listings)


def test_optional_unknowns_persist_without_defaults(case):
    result = publish(case, request_for(case))
    with Session(case.engine) as session:
        listing = session.get(Listing, result.listing_id)
        unit = session.get(Unit, listing.unit_id)
        assert unit.bedrooms is unit.bathrooms is unit.area_sqft is None
        assert session.get(Property, unit.property_id).property_type is None
        observation = session.scalar(select(ListingObservation).where(ListingObservation.listing_id == listing.id))
        assert observation.landlord_resident is None
        assert observation.two_occupants_allowed is None
        assert observation.two_occupant_rent_sgd is None


def test_room_facts_survive_owner_normalization_projection_and_two_person_search(case):
    request = request_for(
        case,
        rental_mode="shared",
        max_occupants=2,
        landlord_resident=False,
        two_occupants_allowed=True,
        two_occupant_rent_sgd="2700.00",
        utilities_included=True,
        cooking_allowed=False,
        private_bathroom=True,
    )
    result = publish(case, request)
    with Session(case.engine) as session:
        observation = session.scalar(
            select(ListingObservation).where(ListingObservation.listing_id == result.listing_id)
        )
        assert observation.max_occupants == 2
        assert observation.landlord_resident is False
        assert observation.two_occupants_allowed is True
        assert observation.two_occupant_rent_sgd == 2700
        assert observation.utilities_included is True
        assert observation.cooking_allowed is False
        assert observation.private_bathroom is True
        assert observation.normalization_metadata["fields"]["two_occupants_allowed"]["status"] == "PRESENT"
        assert observation.normalization_metadata["fields"]["cooking_allowed"]["value"] is False
        search = search_listings(
            session,
            ListingSearchRequest(criteria=(ScreeningCriterion(
                criterion_id="people", kind=CriterionKind.HARD,
                type="minimum_supported_occupants", target=2,
            ),), locations=("18 Example Road",)),
        )
        item = next(row for row in search.listings if row.listing_id == result.listing_id)
        assert item.eligibility.value == "eligible"
        assert item.two_occupants_allowed is True
        assert item.two_occupant_rent_sgd == 2700
        assert item.landlord_resident is False
        assert item.field_statuses["two_occupants_allowed"] == "PRESENT"


def test_room_capacity_without_two_person_permission_is_pending_and_false_excludes(case):
    unknown = publish(case, request_for(case, rental_mode="shared", max_occupants=2))
    refused = publish(case, request_for(
        case, rental_mode="shared", max_occupants=2, two_occupants_allowed=False
    ))
    with Session(case.engine) as session:
        search = search_listings(
            session,
            ListingSearchRequest(criteria=(ScreeningCriterion(
                criterion_id="people", kind=CriterionKind.HARD,
                type="minimum_supported_occupants", target=2,
            ),), locations=("18 Example Road",)),
        )
        assert any(row.listing_id == unknown.listing_id and row.eligibility.value == "needs_confirmation" for row in search.listings)
        assert all(row.listing_id != refused.listing_id for row in search.listings)
        assert any(item.criterion_id == "people:two_occupants_allowed" for item in search.hard_failure_summary)


def test_two_person_budget_uses_two_person_price_and_unknown_stays_pending(case):
    expensive = publish(case, request_for(
        case, rental_mode="shared", max_occupants=2,
        two_occupants_allowed=True, two_occupant_rent_sgd="2700",
    ))
    unknown_price = publish(case, request_for(
        case, rental_mode="shared", max_occupants=2,
        two_occupants_allowed=True,
    ))
    with Session(case.engine) as session:
        search = search_listings(
            session,
            ListingSearchRequest(
                rental_mode="shared",
                criteria=(
                    ScreeningCriterion(
                        criterion_id="people", kind=CriterionKind.HARD,
                        type="minimum_supported_occupants", target=2,
                    ),
                    ScreeningCriterion(
                        criterion_id="budget", kind=CriterionKind.HARD,
                        type="maximum_monthly_rent_sgd", target=2500,
                    ),
                ),
                locations=("18 Example Road",),
            ),
        )
        assert all(row.listing_id != expensive.listing_id for row in search.listings)
        pending = next(row for row in search.listings if row.listing_id == unknown_price.listing_id)
        assert pending.eligibility.value == "needs_confirmation"
        assert "two_occupant_rent_sgd" in pending.missing_fields
        assert any(
            item.criterion_id == "budget" and item.count >= 1
            for item in search.hard_failure_summary
        )


def test_replay_after_commit_and_archive_is_historical_and_does_not_write(case):
    request = request_for(case)
    first = publish(case, request)
    before = counts(case.engine)
    with Session(case.engine) as session, session.begin():
        session.get(Listing, first.listing_id).publication_status = "archived"
    second = publish(case, request)
    assert second.model_dump(exclude={"replayed"}) == first.model_dump(
        exclude={"replayed"}
    )
    assert second.replayed and counts(case.engine) == before
    with Session(case.engine) as session:
        assert session.get(Listing, first.listing_id).publication_status == "archived"


def test_pre_upgrade_owner_receipt_replays_and_deduplicates_without_new_facts(case):
    request = request_for(case)
    first = publish(case, request)
    normalized = normalize_fields(request.listing.raw_fields(), approved_source_contract=False)
    old_request_hash = owner_listings._legacy_request_hash(request)
    old_content_hash = owner_listings._legacy_content_fingerprint(
        normalized, request.listing, ["a" * 64]
    )
    assert old_request_hash and old_content_hash
    with Session(case.engine) as session, session.begin():
        receipt = session.get(OwnerListingSubmission, first.submission_id)
        receipt.fingerprint_version = "owner-intake-v1"
        receipt.request_hash = old_request_hash
        receipt.content_fingerprint = old_content_hash
    before = counts(case.engine)
    assert publish(case, request).replayed
    assert counts(case.engine) == before
    duplicate = publish(case, request_for(case))
    assert duplicate.outcome == "duplicate"
    assert duplicate.listing_id == first.listing_id
    changed = request.model_dump(mode="json")
    changed["listing"]["two_occupants_allowed"] = True
    with pytest.raises(OwnerIntakeError) as error:
        publish(case, FinalizeRequest.model_validate(changed))
    assert error.value.code == "OWNER_INTAKE.IDEMPOTENCY_CONFLICT"


@pytest.mark.parametrize("change", ["price", "order"])
def test_reusing_operation_identity_for_different_content_conflicts(case, change):
    request = request_for(case, hashes=("a" * 64, "b" * 64))
    publish(case, request)
    before = counts(case.engine)
    payload = request.model_dump(mode="json")
    if change == "price":
        payload["listing"]["monthly_rent_sgd"] = "2500"
    else:
        payload["media_ids"].reverse()
    with pytest.raises(OwnerIntakeError) as error:
        publish(case, FinalizeRequest.model_validate(payload))
    assert error.value.code == "OWNER_INTAKE.IDEMPOTENCY_CONFLICT"
    assert error.value.status_code == 409 and counts(case.engine) == before


def test_exact_duplicate_across_sessions_preserves_archived_listing_and_media(case):
    first = publish(case, request_for(case, monthly_rent_sgd="2400.00"))
    with Session(case.engine) as session, session.begin():
        session.get(Listing, first.listing_id).publication_status = "archived"
    request = request_for(
        case, monthly_rent_sgd="2400", address=" 18   Example Road #02-11 "
    )
    before = counts(case.engine)
    duplicate = publish(case, request)
    assert duplicate.outcome == "duplicate" and duplicate.listing_id == first.listing_id
    assert duplicate.publication_status == "archived"
    assert counts(case.engine) == (*before[:4], before[4] + 1)
    assert publish(case, request).replayed
    with Session(case.engine) as session:
        assert session.get(ListingMedia, request.media_ids[0]).listing_id is None


def test_duplicate_can_read_a_listing_with_more_media_than_one_upload_allows(case):
    first = publish(case, request_for(case))
    # Existing inventory can acquire more media through other authorized workflows.
    extra = request_for(case, hashes=("b" * 64,) * 20)
    with Session(case.engine) as session, session.begin():
        for position, media_id in enumerate(extra.media_ids, start=1):
            asset = session.get(ListingMedia, media_id)
            asset.listing_id = first.listing_id
            asset.position = position
    duplicate = publish(case, request_for(case))
    assert duplicate.outcome == "duplicate"
    assert duplicate.listing_id == first.listing_id
    assert duplicate.media_count == 21


@pytest.mark.parametrize(
    "changes",
    [
        {"address": "18 Example Road #02-12"},
        {"rental_mode": "shared"},
        {"monthly_rent_sgd": 2401},
        {"description": "Different room"},
        {"landlord_resident": False},
        {"two_occupants_allowed": True},
        {"two_occupant_rent_sgd": "2700"},
        {"utilities_included": False},
        {"cooking_allowed": True},
        {"private_bathroom": True},
        {"hashes": ("c" * 64,)},
        {"lease_term": "6 months"},
    ],
)
def test_different_facts_never_auto_merge(case, changes):
    first = publish(case, request_for(case))
    second = publish(case, request_for(case, **changes))
    assert first.listing_id != second.listing_id and second.outcome == "created"


def test_duplicates_are_scoped_to_owner_and_source(case):
    first = publish(case, request_for(case))
    second_case = SimpleNamespace(
        engine=case.engine, source=case.source, owner="other-" + uuid4().hex
    )
    assert publish(second_case, request_for(second_case)).listing_id != first.listing_id
    with Session(case.engine) as session, session.begin():
        source = ListingSource(name="Another source", source_type="user_import")
        session.add(source)
        session.flush()
        source_id = source.id
    third_case = SimpleNamespace(engine=case.engine, source=source_id, owner=case.owner)
    assert publish(third_case, request_for(third_case)).listing_id != first.listing_id


@pytest.mark.parametrize("same_session", [True, False])
def test_concurrent_requests_commit_only_one_core_graph(case, same_session):
    first = request_for(case)
    second = first if same_session else request_for(case)
    before = counts(case.engine)
    barrier = Barrier(2)

    def run(request):
        barrier.wait(timeout=5)
        return publish(case, request)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(run, request) for request in (first, second)]
        results = [future.result(timeout=20) for future in futures]
    assert results[0].listing_id == results[1].listing_id
    assert counts(case.engine) == tuple(
        value + (1 if index < 4 or same_session else 2)
        for index, value in enumerate(before)
    )
    assert sorted(item.replayed for item in results) == (
        [False, True] if same_session else [False, False]
    )
    assert sorted(item.outcome for item in results) == (
        ["created", "created"] if same_session else ["created", "duplicate"]
    )


@pytest.mark.parametrize(
    "problem", ["foreign", "wrong_session", "used", "missing", "video"]
)
def test_media_checks_prevent_unauthorized_or_incomplete_publication(case, problem):
    request = request_for(
        case,
        owner="foreign" if problem == "foreign" else None,
        media_type="video" if problem == "video" else "image",
    )
    if problem == "used":
        first = publish(case, request)
        with Session(case.engine) as session, session.begin():
            # Emulate a different operation trying to reuse an already-linked asset.
            session.get(ListingMedia, request.media_ids[0]).upload_session_id = (
                upload := uuid4()
            )
        request = request.model_copy(update={"upload_session_id": upload})
        assert first.listing_id
    elif problem == "wrong_session":
        request = request.model_copy(update={"upload_session_id": uuid4()})
    elif problem == "missing":
        request = request.model_copy(update={"media_ids": [uuid4()]})
    before = counts(case.engine)
    with pytest.raises(OwnerIntakeError) as error:
        publish(case, request)
    assert error.value.status_code == 422 and counts(case.engine) == before


@pytest.mark.parametrize("phase", ["normalize", "attach", "record", "commit"])
def test_failure_rolls_back_entire_graph_and_allows_retry(case, monkeypatch, phase):
    request = request_for(case)
    before = counts(case.engine)

    def fail(*args):
        raise SQLAlchemyError("injected database failure containing private details")

    with monkeypatch.context() as patch:
        if phase == "normalize":
            original = owner_listings.normalize_single_listing

            def after_normalize(*args, **kwargs):
                original(*args, **kwargs)
                fail()

            patch.setattr(owner_listings, "normalize_single_listing", after_normalize)
        elif phase in {"attach", "record"}:
            original = getattr(OwnerListingRepository, phase)

            def after_write(*args, **kwargs):
                original(*args, **kwargs)
                fail()

            patch.setattr(OwnerListingRepository, phase, after_write)
        with Session(case.engine) as session:
            if phase == "commit":
                event.listen(session, "before_commit", fail)
            with pytest.raises(SQLAlchemyError), session.begin():
                publish_owner_listing(
                    session,
                    owner=case.owner,
                    request=request,
                    source_id=str(case.source),
                )
    assert counts(case.engine) == before
    with Session(case.engine) as session:
        assert session.get(ListingMedia, request.media_ids[0]).listing_id is None
    assert publish(case, request).outcome == "created"


@pytest.mark.parametrize("source", ["", "invalid", "missing", "portal"])
def test_configuration_errors_have_no_core_side_effects(case, source):
    source_id = str(uuid4()) if source == "missing" else source
    if source == "portal":
        with Session(case.engine) as session, session.begin():
            portal = ListingSource(
                name="Portal", source_type="property_portal", platform="example.test"
            )
            session.add(portal)
            session.flush()
            source_id = str(portal.id)
    request = request_for(case)
    before = counts(case.engine)
    with (
        Session(case.engine) as session,
        pytest.raises(OwnerIntakeError) as error,
        session.begin(),
    ):
        publish_owner_listing(
            session, owner=case.owner, request=request, source_id=source_id
        )
    assert error.value.status_code == 503 and counts(case.engine) == before


@pytest.fixture
def client(case, monkeypatch):
    def session_dependency():
        with Session(case.engine) as session:
            yield session

    app.dependency_overrides[owner_listing.db_session] = session_dependency
    app.dependency_overrides[authorize_listing_intake] = lambda: AuthenticatedPrincipal(
        case.owner, {}
    )
    monkeypatch.setattr(settings, "CONVERSATIONAL_INTAKE_SOURCE_ID", str(case.source))
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_http_success_replay_conflict_validation_and_private_failure(
    case, client, monkeypatch
):
    request = request_for(case)
    payload = request.model_dump(mode="json")
    first = client.post("/api/v1/owner-listings", json=payload)
    assert first.status_code == 200 and first.json()["outcome"] == "created"
    replay = client.post("/api/v1/owner-listings", json=payload)
    assert replay.json()["replayed"] is True
    payload["listing"]["monthly_rent_sgd"] = 2600
    assert client.post("/api/v1/owner-listings", json=payload).status_code == 409
    payload["listing"]["monthly_rent_sgd"] = 0
    invalid = client.post("/api/v1/owner-listings", json=payload)
    assert invalid.status_code == 422
    assert invalid.json()["error"]["details"][0]["location"][-1] == "monthly_rent_sgd"

    def fail(*args, **kwargs):
        raise SQLAlchemyError("private SQL password")

    monkeypatch.setattr(owner_listing, "publish_owner_listing", fail)
    response = client.post(
        "/api/v1/owner-listings", json=request.model_dump(mode="json")
    )
    assert response.status_code == 503 and "private" not in response.text


def test_owner_chat_cannot_claim_ready_with_missing_or_invalid_facts(
    case, client, monkeypatch
):
    from contextlib import nullcontext

    monkeypatch.setattr(
        owner_listing,
        "SessionFactory",
        SimpleNamespace(begin=lambda: nullcontext(None)),
    )
    monkeypatch.setattr(
        owner_listing,
        "resolve_agent_release",
        lambda *args, **kwargs: SimpleNamespace(id=uuid4()),
    )
    proposal = {"address": "Known address"}

    class Runtime:
        def __init__(self, release):
            pass

        def generate_structured(self, **kwargs):
            return SimpleNamespace(
                value=owner_listing.OwnerChatModelOutput(
                    reply="Ready", ready=True, listing=proposal
                ),
                generation=SimpleNamespace(model="fixture"),
                fallback_used=False,
            )

    monkeypatch.setattr(owner_listing, "AgentRuntime", Runtime)
    response = client.post(
        "/api/v1/owner-chat",
        json={"messages": [{"role": "user", "content": "Publish"}]},
    )
    assert response.status_code == 200
    assert not response.json()["ready"]
    assert {item["field"] for item in response.json()["field_issues"]} == {
        "monthly_rent_sgd",
        "rental_mode",
    }
    proposal.update(monthly_rent_sgd=2400, rental_mode="shared", bathrooms=-1)
    response = client.post(
        "/api/v1/owner-chat",
        json={"messages": [{"role": "user", "content": "Publish"}]},
    )
    assert (
        not response.json()["ready"]
        and response.json()["field_issues"][0]["field"] == "bathrooms"
    )


@pytest.mark.parametrize(
    ("message", "proposal", "expected"),
    [
        (
            "合租单间，可住两人，两人月租2700，房东不住，允许做饭",
            {"address": "18 Example Road", "monthly_rent_sgd": 2400, "rental_mode": "shared"},
            {
                "two_occupants_allowed": True,
                "two_occupant_rent_sgd": "2700",
                "landlord_resident": False,
                "cooking_allowed": True,
            },
        ),
        (
            "房东可能不住，两人月租大概2700",
            {
                "address": "18 Example Road", "monthly_rent_sgd": 2400,
                "rental_mode": "shared", "landlord_resident": False,
                "two_occupant_rent_sgd": 2700,
            },
            {"landlord_resident": None, "two_occupant_rent_sgd": None},
        ),
        (
            "这是合租单间，地址是 18 Example Road",
            {
                "address": "18 Example Road", "monthly_rent_sgd": 2400,
                "rental_mode": "shared", "landlord_resident": False,
                "two_occupants_allowed": True,
            },
            {"landlord_resident": None, "two_occupants_allowed": None},
        ),
    ],
)
def test_owner_chat_reconciles_explicit_facts_and_uncertainty(
    case, client, monkeypatch, message, proposal, expected
):
    from contextlib import nullcontext

    monkeypatch.setattr(
        owner_listing, "SessionFactory",
        SimpleNamespace(begin=lambda: nullcontext(None)),
    )
    monkeypatch.setattr(
        owner_listing, "resolve_agent_release",
        lambda *args, **kwargs: SimpleNamespace(id=uuid4()),
    )

    class Runtime:
        def __init__(self, release):
            pass

        def generate_structured(self, **kwargs):
            prompt = kwargs["messages"][0]["content"]
            assert "two_occupants_allowed" in prompt
            assert "two_occupant_rent_sgd" in prompt
            return SimpleNamespace(
                value=owner_listing.OwnerChatModelOutput(
                    reply="居住条件已确认。", ready=True, listing=proposal
                ),
                generation=SimpleNamespace(model="fixture"),
                fallback_used=False,
            )

    monkeypatch.setattr(owner_listing, "AgentRuntime", Runtime)
    response = client.post(
        "/api/v1/owner-chat",
        json={"messages": [{"role": "user", "content": message}]},
    )
    assert response.status_code == 200
    listing = response.json()["listing"]
    assert all(listing[field] == value for field, value in expected.items())
    if any(value is None for value in listing.values()):
        assert "已确认" not in response.json()["reply"]
        assert "待核实" in response.json()["reply"]


def test_owner_chat_keeps_manually_confirmed_facts_until_latest_user_correction(
    case, client, monkeypatch
):
    from contextlib import nullcontext

    monkeypatch.setattr(
        owner_listing,
        "SessionFactory",
        SimpleNamespace(begin=lambda: nullcontext(None)),
    )
    monkeypatch.setattr(
        owner_listing,
        "resolve_agent_release",
        lambda *args, **kwargs: SimpleNamespace(id=uuid4()),
    )

    class Runtime:
        def __init__(self, release):
            pass

        def generate_structured(self, **kwargs):
            return SimpleNamespace(
                value=owner_listing.OwnerChatModelOutput(
                    reply="还有其他要求吗？",
                    ready=True,
                    listing={
                        "address": "18 Example Road",
                        "monthly_rent_sgd": 2400,
                        "rental_mode": "shared",
                        "landlord_resident": True,
                    },
                ),
                generation=SimpleNamespace(model="fixture"),
                fallback_used=False,
            )

    monkeypatch.setattr(owner_listing, "AgentRuntime", Runtime)
    current_draft = {
        "address": "18 Example Road",
        "monthly_rent_sgd": 2400,
        "rental_mode": "shared",
        "landlord_resident": False,
        "two_occupants_allowed": True,
    }
    body = {
        "current_draft": current_draft,
        "messages": [
            {"role": "user", "content": "房东同住"},
            {"role": "assistant", "content": "我记下了。"},
            {"role": "user", "content": "还有停车位吗？"},
        ],
    }
    retained = client.post("/api/v1/owner-chat", json=body)
    assert retained.status_code == 200
    assert retained.json()["listing"]["landlord_resident"] is False
    assert retained.json()["listing"]["two_occupants_allowed"] is True
    body["messages"][-1]["content"] = "更正：房东同住"
    corrected = client.post("/api/v1/owner-chat", json=body)
    assert corrected.status_code == 200
    assert corrected.json()["listing"]["landlord_resident"] is True
    assert corrected.json()["listing"]["two_occupants_allowed"] is True


def test_database_constraints_and_backend_only_receipts(case):
    result = publish(case, request_for(case))
    with Session(case.engine) as session:
        receipt = session.get(OwnerListingSubmission, result.submission_id)
        values = {
            column.name: getattr(receipt, column.name)
            for column in OwnerListingSubmission.__table__.columns
        }
    for changes in ({"id": uuid4()}, {"id": uuid4(), "upload_session_id": uuid4()}):
        with (
            Session(case.engine) as session,
            pytest.raises(IntegrityError),
            session.begin(),
        ):
            session.add(OwnerListingSubmission(**(values | changes)))
            session.flush()
    with case.engine.connect() as connection:
        for role in ("anon", "authenticated"):
            if connection.scalar(
                text("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=:role)"),
                {"role": role},
            ):
                assert not connection.scalar(
                    text(
                        "SELECT has_table_privilege(:role, 'owner_listing_submissions', 'SELECT,INSERT,UPDATE,DELETE')"
                    ),
                    {"role": role},
                )


def test_migration_down_and_up_preserve_existing_core_records(case):
    result = publish(case, request_for(case))
    before = counts(case.engine)
    migration = (
        ScriptDirectory.from_config(
            Config(str(Path(__file__).parents[1] / "alembic.ini"))
        )
        .get_revision("20261011_0036")
        .module
    )
    with (
        case.engine.begin() as connection,
        Operations.context(MigrationContext.configure(connection)),
    ):
        migration.downgrade()
        assert (
            connection.scalar(text("SELECT to_regclass('owner_listing_submissions')"))
            is None
        )
        migration.upgrade()
    assert counts(case.engine)[:4] == before[:4]
    with Session(case.engine) as session:
        assert session.get(Listing, result.listing_id).status == "active"
