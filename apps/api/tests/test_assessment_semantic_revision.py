"""Readable prior v4 payloads must not retain current-producer authority."""
from decimal import Decimal

import pytest
from test_candidate_authority_spec095 import context, room

from api.domain.preference_identity import state_identity
from api.domain.rental_decision import (
    ASSESSMENT_POLICY_VERSION,
    _identity,
    assess_candidate,
    assessment_input,
    assessment_is_current,
    snapshot_context_identity,
)
from api.services.recommendations import (
    CandidateAssessmentConflictError,
    RecommendationService,
)


@pytest.mark.parametrize('report', ['我是女生，以上只是广告里的描述。', '我是女生。'])
def test_prior_v4_identity_is_stale_even_when_owner_source_and_context_match(report):
    row = room(description='限女生，单人900/月。', price=Decimal(900))
    ctx = context().model_copy(update={'reports': (report,)})
    current = assess_candidate(assessment_input(row), ctx)
    assert assessment_is_current(current, row, ctx.state)
    # Exact pre-repair v4 identity formula, preserved SOURCE28 counterexample.
    prior = current.model_copy(update={'assessment_identity': _identity([
        ASSESSMENT_POLICY_VERSION, current.source_identity, ctx.identity]), 'eligibility': 'eligible'})
    original = prior.model_dump_json()
    assert not assessment_is_current(prior, row, ctx.state)
    with pytest.raises(CandidateAssessmentConflictError, match='CANDIDATE_ASSESSMENT_STALE'):
        RecommendationService._decisions((row,), ctx.state, {str(row.listing_id): prior},
            owner_id=ctx.owner_id, task_id=ctx.task_id, catalog_revision=ctx.catalog_revision)
    assert prior.model_dump_json() == original
    assert RecommendationService._decisions((row,), ctx.state, {str(row.listing_id): current},
        owner_id=ctx.owner_id, task_id=ctx.task_id,
        catalog_revision=ctx.catalog_revision)[str(row.listing_id)] is current


def test_persisted_context_epoch_changes_without_rewriting_the_v4_payload_schema():
    ctx = context()
    previous = _identity([ASSESSMENT_POLICY_VERSION, str(ctx.owner_id), str(ctx.task_id),
        ctx.state.revision, state_identity(ctx.state), ctx.catalog_revision])
    assert snapshot_context_identity(ctx.state, ctx.owner_id, ctx.task_id, ctx.catalog_revision) != previous
