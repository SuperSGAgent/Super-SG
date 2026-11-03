"""Original owned universal quantifiers compose with existing signed predicates."""
import json
from decimal import Decimal
from pathlib import Path

import pytest
from test_candidate_authority_spec095 import context, room
from test_original_compositional_need_grammar import checked_changes, tools_for

from api.domain.rental_decision import (
    ASSESSMENT_POLICY_VERSION,
    _identity,
    assess_candidate,
    assessment_input,
    assessment_is_current,
)
from api.domain.rental_progressive import bind_task_proposal_v2
from api.domain.rental_user_choices import project_user_choices
from api.services.recommendations import RecommendationService

ORIGINAL = json.loads((Path(__file__).parent / 'fixtures/original_owned_universal_smoking.json').read_text())


def smoking(report):
    return next((f for f in project_user_choices((report,)) if f.topic == 'smoking'), None)


@pytest.mark.parametrize('report,value', [
    ('我们都不吸烟。', 'no_smoking'),
    ('我们也都不抽烟。', 'no_smoking'),
    ('我们现在都不吸烟。', 'no_smoking'),
    ('我们都吸烟。', 'smokes'),
    ('我们也都抽烟。', 'smokes'),
    ('我们都不吸烟，但朋友吸烟。', 'no_smoking'),
    ('我们都不吸烟，但先生吸烟。', 'no_smoking'),  # no actual co-renter proof
    ('我们都不吸烟，但广告说我吸烟。', 'no_smoking'),
    ('我们都不吸烟，但假如我吸烟。', 'no_smoking'),
    ('我们不吸烟。', 'no_smoking'),
    ('我吸烟。', 'smokes'),
])
def test_current_owned_universal_retains_original_quote_and_offsets(report, value):
    fact = smoking(report)
    assert fact is not None and fact.value == value
    assert report[slice(*fact.span)] == fact.quote
    assert fact.authority == 'owned_user_report_not_property_fact'


@pytest.mark.parametrize('report', [
    '我们不都吸烟。', '并不是我们都不吸烟。', '不是我们都不吸烟。',
    '广告说：“我们都不吸烟。”', '假如我们都不吸烟。',
    '以前我们都不吸烟。', '他们都不吸烟。',
    '我们都不吸烟，这只是朋友的情况。',
    '我们都不吸烟，但我吸烟。', '我们都不吸烟，但是我们都吸烟。',
    '但我朋友都不吸烟。', '我们都不吸烟吗？',
])
def test_universal_does_not_remove_quantifier_negation_or_actor_provenance(report):
    assert smoking(report) is None


@pytest.mark.parametrize('message,topic,value', [
    ('我们都没有宠物。', 'pets', 'no_pets'),
    ('我们也都不带访客。', 'visitors', 'not_required'),
    ('我们都不带访客，但是我需要带访客。', 'visitors', None),
])
def test_shared_predicate_composition_not_a_smoking_wholephrase_patch(message, topic, value):
    fact = next((f for f in project_user_choices((message,)) if f.topic == topic), None)
    assert (fact.value if fact else None) == value


def test_full_original_schema_proposal_saves_atomic_needs_and_uses_actual_report():
    message = ORIGINAL['complete_user_message']
    tools = tools_for(message)
    proposal = ORIGINAL['initial_proposal']
    bind_task_proposal_v2(proposal['task_context'], message=message)
    checked = checked_changes(tools, proposal['changes'])
    assert not checked.rejected_targets, checked.issues
    tools.execute(checked.accepted_action, session=None, provider=None)
    values = {v.field.value: v.value for v in tools.state.values}
    assert values['budget.max_monthly_sgd'] == 3200
    assert values['household.occupants'] == 2
    fact = smoking(message)
    assert fact and fact.value == 'no_smoking' and fact.quote == '我们都不吸烟'
    ctx = context(2).model_copy(update={'state': tools.state, 'reports': (message,)})
    row = room(description='两个人住1200一个月。No smoking.', price=Decimal(1200))
    decision = assess_candidate(assessment_input(row), ctx)
    condition = next(c for c in decision.conditions if c.topic == 'smoking')
    assert condition.outcome == 'pass' and condition.quote == 'No smoking'


@pytest.mark.parametrize('report,outcome', [
    ('我们都不吸烟。', 'pass'), ('我们都吸烟。', 'conflict'),
    ('我们不都吸烟。', 'needs_user'), ('广告说我们都不吸烟。', 'needs_user'),
    ('我们都不吸烟，但我吸烟。', 'needs_user'),
])
def test_same_canonical_ad_condition_respects_signed_owned_report(report, outcome):
    row = room(description='两个人住1200一个月。No smoking.', price=Decimal(1200))
    ctx = context(2).model_copy(update={'reports': (report,)})
    decision = assess_candidate(assessment_input(row), ctx)
    assert next(c for c in decision.conditions if c.topic == 'smoking').outcome == outcome
    assert decision.eligibility == {'pass': 'eligible', 'conflict': 'excluded',
                                    'needs_user': 'needs_clarification'}[outcome]
    assert decision.qualified_monthly_price.amount == 1200
    assert decision.qualified_monthly_price.occupants == 2


def test_old_r4_same_raw_report_proof_stays_lossless_but_cannot_be_restamped():
    row = room(description='两个人住1200一个月。No smoking.', price=Decimal(1200))
    ctx = context(2).model_copy(update={'reports': ('我们都不吸烟。',)})
    current = assess_candidate(assessment_input(row), ctx)
    prior = current.model_copy(update={'assessment_identity': _identity([
        ASSESSMENT_POLICY_VERSION, 'owned-conversation-provenance-20261101-r4',
        current.source_identity, ctx.identity,
    ]), 'eligibility': 'needs_clarification'})
    raw = prior.model_dump_json()
    restored = type(current).model_validate_json(raw)
    assert restored.model_dump_json() == raw
    assert not assessment_is_current(prior, row, ctx.state)
    assert not assessment_is_current(restored, row, ctx.state)
    assert assessment_is_current(current, row, ctx.state)
    assert prior.source_identity == current.source_identity
    with pytest.raises(ValueError, match='ASSESSMENT_STALE'):
        RecommendationService._decisions((row,), ctx.state, {str(row.listing_id): prior},
            owner_id=ctx.owner_id, task_id=ctx.task_id, catalog_revision=ctx.catalog_revision)
