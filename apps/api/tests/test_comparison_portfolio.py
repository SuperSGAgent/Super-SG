"""Budget evidence diversity without turning price into quality or proximity."""
from types import SimpleNamespace
from uuid import uuid4

from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState, PreferenceValue
from api.services.candidate_pool import comparison_ids, shortlist_rows


def fixture():
    state = PreferenceState(values=(
        PreferenceValue(field='household.occupants', value=1, strength='hard', source_message_id='party', evidence_text='一人入住'),
        PreferenceValue(field='budget.max_monthly_sgd', value=1500, strength='hard', source_message_id='cap', evidence_text='最多1500'),
        PreferenceValue(field='destination.school', value='NUS', strength='hard', source_message_id='school', evidence_text='NUS'),
    ))
    def row(price, near):
        return SimpleNamespace(listing_id=uuid4(), observation_id=uuid4(),
            monthly_rent_sgd=price, hard_failure_reasons=(), title='普通房',
            description=f'单人{price}/月。' if price is not None else '租金面议。', advisor_evidence=None,
            match_reasons=(SimpleNamespace(code='DESTINATION_COARSE_HINT'),) if near else ())
    rows = [row(None, True) for _ in range(5)] + [row(1400, False), row(1000, False)]
    tools = SimpleNamespace(state=state, search_identity=state_identity(state),
        search_result=SimpleNamespace(listings=rows), observations={},
        observed_listing_ids={r.listing_id for r in rows})
    return tools, rows


def test_reserve_only_one_known_price_tradeoff_without_dropping_best_nearby_leads():
    tools, rows = fixture()
    before = tools.state.model_dump(mode='json')
    selected = shortlist_rows(tools)
    assert selected == rows[:3] + [rows[5]]
    assert rows[6] not in selected  # Cheaper alone is not better.
    assert comparison_ids(SimpleNamespace(listing_ids=(rows[0].listing_id,)), tools) == tuple(r.listing_id for r in selected)
    assert tools.state.model_dump(mode='json') == before


def test_existing_priced_nearby_batch_is_not_replaced_by_cheapest_remote_offer():
    tools, rows = fixture()
    rows[0].monthly_rent_sgd = 1450
    rows[0].description = '单人1450/月。'
    selected = shortlist_rows(tools)
    assert all(r in rows[:5] for r in selected)


def test_no_slot_is_reserved_for_over_cap_or_known_conflicting_offer():
    tools, rows = fixture()
    rows[5].monthly_rent_sgd = 1600
    rows[5].description = '单人1600/月。'
    rows[6].hard_failure_reasons = ('known_conflict',)
    assert all(r in rows[:5] for r in shortlist_rows(tools))


def test_hidden_price_source_is_not_silently_measured_and_explicit_draft_ids_keep_slots():
    tools, rows = fixture()
    tools.observed_listing_ids -= {r.listing_id for r in rows[5:]}
    ids = comparison_ids(SimpleNamespace(listing_ids=(rows[0].listing_id,)), tools)
    assert not set(ids) & {r.listing_id for r in rows[5:]}
    explicit = tuple(r.listing_id for r in rows[:4])
    assert comparison_ids(SimpleNamespace(listing_ids=explicit), tools) == explicit


def test_single_slot_and_no_coherent_prices_do_not_force_a_tradeoff():
    tools, rows = fixture()
    assert shortlist_rows(tools, limit=1) == rows[:1]
    for row in rows:
        row.monthly_rent_sgd = None
        row.description = '租金面议。'
    assert shortlist_rows(tools) == rows[:4]
