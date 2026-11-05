"""A changed shared ownership predicate must fence prior producer verdicts."""
from decimal import Decimal

import pytest
from test_candidate_authority_spec095 import context, room

from api.domain.preference_identity import state_identity
from api.domain.rental_decision import (
    ASSESSMENT_POLICY_VERSION,
    ASSESSMENT_SEMANTIC_REVISION,
    _identity,
    assess_candidate,
    assessment_input,
    assessment_is_current,
    snapshot_context_identity,
)


@pytest.mark.parametrize('prior_revision', ['r5', 'r6', 'r7', 'r8', 'r9', 'r10', 'r11', 'r16'])
def test_prior_r2_readable_but_not_current_after_shared_scope_change(prior_revision):
    assert ASSESSMENT_SEMANTIC_REVISION == 'route-admission-separation-20261106-r17'
    row = room(description='限女生，单人900/月。', price=Decimal(900))
    ctx = context().model_copy(update={'reports': (
        '我是女生。刚才那句只是房源里的示例，不是我的实际情况。',
    )})
    current = assess_candidate(assessment_input(row), ctx)
    assert assessment_is_current(current, row, ctx.state)
    prior = current.model_copy(update={
        'assessment_identity': _identity([
            ASSESSMENT_POLICY_VERSION, 'owned-conversation-provenance-'
            + ('20261103-' if prior_revision in {'r9', 'r10', 'r11', 'r16'} else '20261102-') + prior_revision,
            current.source_identity, ctx.identity,
        ]),
        'eligibility': 'eligible',
    })
    original = prior.model_dump_json()
    cold_prior = type(current).model_validate_json(original)
    cold_current = type(current).model_validate_json(current.model_dump_json())
    assert not assessment_is_current(cold_prior, row, ctx.state)
    # The server-only assessment context is deliberately not serialized. A
    # readable payload alone cannot regain producer authority on cold load.
    assert not assessment_is_current(cold_current, row, ctx.state)
    rebuilt_context = type(ctx).model_validate_json(ctx.model_dump_json())
    rebuilt = assess_candidate(assessment_input(row), rebuilt_context)
    assert rebuilt.assessment_identity == current.assessment_identity
    assert assessment_is_current(rebuilt, row, ctx.state)
    assert cold_prior.model_dump_json() == original


@pytest.mark.parametrize('prior_revision', ['r5', 'r6', 'r7', 'r8', 'r9', 'r10', 'r16'])
def test_prior_r2_snapshot_context_is_not_restamped_current(prior_revision):
    ctx = context()
    previous = _identity([
        ASSESSMENT_POLICY_VERSION, 'owned-conversation-provenance-'
        + ('20261103-' if prior_revision in {'r9', 'r10', 'r16'} else '20261102-') + prior_revision,
        str(ctx.owner_id), str(ctx.task_id), ctx.state.revision,
        state_identity(ctx.state), ctx.catalog_revision,
    ])
    assert snapshot_context_identity(ctx.state, ctx.owner_id, ctx.task_id, ctx.catalog_revision) != previous
