"""Same typed reducer is used by staging and commit; no legacy phrase repair."""
import pytest

from api.domain.preferences import (
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)


def apply(message, operations, prior=None):
    prior = prior or PreferenceState()
    patch = PreferencePatch(base_revision=prior.revision, operations=[
        {'op': 'set', 'field': field, 'value': value, 'strength': strength,
         'evidence_text': quote, 'source_message_id': 'current'}
        for field, value, strength, quote in operations])
    return apply_preference_patch(prior, patch, client_message_id='current',
        user_message=message, proposed_profile=None, strict_proposal=True).state


@pytest.mark.parametrize('message,field,value', [
    ('至少两个卧室', 'bedrooms.minimum', 2),
    ('月租控制在一千六以内', 'budget.max_monthly_sgd', 1600),
    ('I am moving with my partner', 'household.occupants', 2),
])
def test_valid_model_meaning_is_not_rejected_by_legacy_lexical_extraction(message, field, value):
    assert apply(message, [(field, value, 'hard', message)]).values[0].value == value


def test_no_inferred_duration_from_near_school_and_no_mutation_on_failure():
    with pytest.raises(ValueError, match='quantity'):
        apply('想靠近学校', [('commute.max_minutes', 15, 'soft', '想靠近学校')])


def test_unrelated_question_noop_preserves_values_and_advances_only_turn_fence():
    state = apply('预算最多1500', [('budget.max_monthly_sgd', 1500, 'hard', '预算最多1500')])
    after = apply('NUS是哪里', [], state)
    assert after.values == state.values
    assert after.revision == state.revision + 1


def test_target_cannot_widen_ceiling_or_use_a_soft_capacity_floor():
    state = apply('预算最多1500', [('budget.max_monthly_sgd', 1500, 'hard', '预算最多1500')])
    with pytest.raises(ValueError, match='exceeds'):
        apply('理想2000', [('budget.target_monthly_sgd', 2000, 'soft', '理想2000')], state)
    with pytest.raises(ValueError, match='hard bound'):
        apply('两人', [('household.occupants', 2, 'soft', '两人')])


def test_search_projection_does_not_reinterpret_quoted_user_language_after_model_commit():
    from api.services.rental_search import search_request_for_preferences
    message = '最高1650，不要改成我一定要包水电'
    state = apply(message, [('budget.max_monthly_sgd', 1650, 'hard', message)])
    request = search_request_for_preferences(state)
    assert not any(c.type == 'utilities_included' for c in request.criteria)
    assert state.consultation.policy_version == 'conversation-agent-v1'
    # Old snapshots retain their explicitly versioned compatibility behavior.
    legacy = state.model_copy(update={'consultation': state.consultation.model_copy(update={'policy_version': 'advisor-policy-v12'})})
    assert any(c.type == 'utilities_included' for c in search_request_for_preferences(legacy).criteria)
    # New request-local tools disable old inference before the first commit too.
    assert not any(c.type == 'utilities_included' for c in search_request_for_preferences(legacy, infer_legacy_evidence=False).criteria)
