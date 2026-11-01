"""Real disposable DB: old derived-cache miss, search, card and persisted snapshot."""
import json
import os
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_rental_constraint_fidelity_postgres import engine as migrated_engine
from test_rental_price_evidence import household
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.config import settings
from api.domain.rental_decision import decision_evidence
from api.domain.search import ListingSearchRequest
from api.persistence.models import (
    Listing,
    ListingEvidenceProjection,
    ListingObservation,
    ListingSearchDocument,
    ListingSource,
    Property,
    RentalRecommendationSnapshot,
    RentalWorkflowRun,
    Unit,
    UserTask,
)
from api.services import evidence_projection as ep
from api.services.recommendations import RecommendationService
from api.services.search import rebuild_search_projection, search_listings

OLD = json.loads((Path(__file__).parent / 'fixtures/old_price_party_derived_cache_v9b.json').read_text())


@pytest.fixture(scope='module')
def postgres_engine():
    # Real search projection SQL/triggers require actual migrations, not the
    # conversational fixture's metadata-only schema. Isolated inherited schema.
    for db in migrated_engine.__wrapped__():
        script = ScriptDirectory(str(Path(__file__).parents[1] / 'alembic'))
        migrations = reversed(list(script.walk_revisions(base='20261019_0037', head='heads')))
        with db.begin() as connection, Operations.context(MigrationContext.configure(connection)):
            for migration in migrations:
                if migration.revision != '20261019_0037':
                    migration.module.upgrade()
        yield db


def test_actual_old_cache_reparse_and_current_singleton_card_snapshot_never_borrow_other_party(agent):  # noqa: F811
    assert OLD['old_parser_version'] != ep.PARSER_VERSION
    assert any(offer['occupants'] == 1 and offer['monthly_total'] == '1800'
        for offer in OLD['payload']['facts']['advertised_offers'])
    state = household().model_copy(update={'values': tuple(p.model_copy(update={'value': 2200})
        if p.field.value == 'budget.max_monthly_sgd' else p for p in household().values)})
    captured = {}
    with agent.factory.begin() as session:
        source = ListingSource(id=uuid4(), source_type='manual', name='source-party local native fixture')
        session.add(source)
        session.flush()
        value = OLD['input']
        listing = Listing(source_id=source.id, external_listing_id=str(uuid4()),
            unit=Unit(property=Property(name=value['address'], address=value['address'], property_type='hdb_block')),
            listing_type=value['listing_type'], status='active', publication_status='published', published_at=datetime.now(UTC),
            observations=[ListingObservation(observed_at=datetime.fromisoformat(value['observed_at']), title=value['title'],
                description=value['description'], asking_rent=1800, currency='SGD', lease_term=value['lease_term'],
                source_provenance='approved', normalization_rule_set_version='spec-002-v1', normalization_metadata=value['metadata'])])
        session.add(listing)
        session.flush()
        assert rebuild_search_projection(session) >= 1
        doc = session.get(ListingSearchDocument, listing.id)
        assert doc is not None
        observation = listing.observations[0]
        actual_input = ep.inputs(doc, observation)
        assert actual_input == value
        cache = session.get(ListingEvidenceProjection, observation.id)
        if cache is not None:
            session.delete(cache)
            session.flush()
        session.info['evidence_projection_stats'] = {'hits': 0, 'misses': 0}
        cold = ep.load_bundles(session, [doc])[listing.id]
        assert session.info['evidence_projection_stats'] == {'hits': 0, 'misses': 1}
        assert not cold['facts']['advertised_offers']
        assert ep.precompute(session, listing.id) == 1
        session.expire_all()
        session.info['evidence_projection_stats'] = {'hits': 0, 'misses': 0}
        hot = ep.load_bundles(session, [doc])[listing.id]
        assert session.info['evidence_projection_stats'] == {'hits': 1, 'misses': 0}
        assert hot['facts'] == cold['facts']
        cache = session.get(ListingEvidenceProjection, observation.id)
        cache.parser_version = OLD['old_parser_version']
        cache.input_sha256 = ep.digest(actual_input)
        cache.payload = deepcopy(OLD['payload'])
        session.flush()
        old_payload = deepcopy(cache.payload)
        session.info['evidence_projection_stats'] = {'hits': 0, 'misses': 0}
        stale = ep.load_bundles(session, [doc])[listing.id]
        assert session.info['evidence_projection_stats'] == {'hits': 0, 'misses': 1}
        assert stale['facts'] == cold['facts']
        session.refresh(cache)
        assert cache.parser_version == OLD['old_parser_version'] and cache.payload == old_payload
        request = ListingSearchRequest(advisor_policy=True, rental_mode='shared', limit=100)
        result = search_listings(session, request)
        found = next(row for row in result.listings if row.listing_id == listing.id)
        assert found.description == value['description'] and str(found.observation_id) == str(observation.id)
        assert not found.advisor_evidence.advertised_offers
        decision = decision_evidence(found, state)
        assert decision.comparable_monthly_total is None and decision.price_status != 'comparable'
        assert not decision.offers
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = state.revision
        for source_only in (False, True):
            run = RentalWorkflowRun(task_id=agent.task, client_message_id=uuid4().hex, request_hash='a' * 64,
                expected_preference_revision=state.revision, status='completed', phase='completed', max_tool_calls=4,
                time_budget_ms=settings.WORKFLOW_TIME_BUDGET_MS,
                deadline_at=datetime.now(UTC) + timedelta(milliseconds=settings.WORKFLOW_TIME_BUDGET_MS))
            session.add(run)
            session.flush()
            experience = RecommendationService(session).build_and_store(user_id=USER_ID, task_id=agent.task,
                workflow_run_id=run.id, state=state, search_request=request, search_result=result,
                source_inspection_ids=(listing.id,) if source_only else ())
            payload = experience.json_payload()
            assert not payload['confirmed_matches']
            if not source_only:
                assert not payload['needs_confirmation']
            else:
                cards = payload['needs_confirmation']
                assert len(cards) == 1 and cards[0]['category'] == 'needs_confirmation'
                assert cards[0]['listing']['description'] == value['description']
            snapshot = session.scalar(select(RentalRecommendationSnapshot).where(RentalRecommendationSnapshot.workflow_run_id == run.id))
            assert snapshot.response_payload == payload
            captured['source_only' if source_only else 'personal'] = {'run_id': str(run.id), 'snapshot': payload}
        captured.update({'old_parser_version': OLD['old_parser_version'], 'new_parser_version': ep.PARSER_VERSION,
            'cold': cold, 'hot': hot, 'old_actual_cache': old_payload, 'stale_reparsed': stale,
            'decision': decision.model_dump(mode='json'), 'raw_observation': value,
            'row_id': str(listing.id), 'observation_id': str(observation.id), 'retrieval_did_not_rewrite_cache': True})
    with agent.factory() as session:
        for key in ('personal', 'source_only'):
            saved = session.scalar(select(RentalRecommendationSnapshot).where(RentalRecommendationSnapshot.workflow_run_id == captured[key]['run_id']))
            assert saved.response_payload == captured[key]['snapshot']
    if folder := os.getenv('V9B_PRICE_PARTY_PROOF_DIR'):
        target = Path(folder) / 'actual-cold-hot-stale-search-card-persist.private.json'
        assert not target.exists()
        target.write_text(json.dumps(captured, ensure_ascii=False, indent=2, default=str))
