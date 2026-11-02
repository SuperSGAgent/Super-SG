"""A truthful no-match result must explain the checked blockers, not erase them."""
from types import SimpleNamespace
from uuid import uuid4

from api.domain.rental_decision import RentalCondition
from api.services.rental_progressive_gate import scoped_evidence_gaps


def condition(topic, outcome):
    return RentalCondition(topic=topic, outcome=outcome, field='description', quote='source quote', reference='observed:source')


def test_verified_over_limit_and_missing_source_are_separate_without_unbound_time_claims():
    rows=(SimpleNamespace(listing_id=uuid4()),SimpleNamespace(listing_id=uuid4()))
    decisions={rows[0].listing_id:SimpleNamespace(conditions=(condition('commute','conflict'),)),
               rows[1].listing_id:SimpleNamespace(conditions=(condition('cooking','needs_source'),condition('party_monthly_price','needs_source')))}
    tools=SimpleNamespace(search_result=SimpleNamespace(listings=rows),fresh_discovery_ids=None)
    result=scoped_evidence_gaps(tools,decision_reader=lambda row:decisions[row.listing_id],chinese=True)
    assert '参考路线超过你设定的通勤硬上限' in result
    assert '做饭规定' in result and '适用人数的月租口径' in result
    assert '没有房源' not in result and '分钟' not in result


def test_diagnostics_use_only_active_new_scope_and_never_infer_conflict_from_unknown():
    old,new=SimpleNamespace(listing_id=uuid4()),SimpleNamespace(listing_id=uuid4())
    decisions={old.listing_id:SimpleNamespace(conditions=(condition('commute','conflict'),)),
               new.listing_id:SimpleNamespace(conditions=(condition('landlord_resident','needs_source'),))}
    tools=SimpleNamespace(search_result=SimpleNamespace(listings=(old,new)),fresh_discovery_ids=(new.listing_id,))
    result=scoped_evidence_gaps(tools,decision_reader=lambda row:decisions[row.listing_id],chinese=True)
    assert '屋主是否同住' in result and '超过' not in result


def test_english_unknown_qualification_is_not_presented_as_satisfied():
    row=SimpleNamespace(listing_id=uuid4());tools=SimpleNamespace(search_result=SimpleNamespace(listings=(row,)),fresh_discovery_ids=None)
    result=scoped_evidence_gaps(tools,decision_reader=lambda row:SimpleNamespace(conditions=(condition('tenant_qualification','needs_source'),)),chinese=False)
    assert 'tenant qualification' in result and 'unverified' in result


def test_source_gap_delivery_explains_checked_hard_bound_without_presenting_unknown_ads(monkeypatch):
    import api.services.rental_progressive_gate as gate
    from api.domain.preferences import PreferenceState
    row=SimpleNamespace(listing_id=uuid4())
    tools=SimpleNamespace(message='预算不变，不放宽通勤要求。',state=PreferenceState(),search_result=SimpleNamespace(listings=(row,)),fresh_discovery_ids=None)
    decision=SimpleNamespace(eligibility='excluded',conditions=(condition('commute','conflict'),condition('cooking','needs_source')))
    monkeypatch.setattr(gate,'current_plan',lambda tools:SimpleNamespace(action='verify_source',question=None))
    monkeypatch.setattr(gate,'decision_for',lambda row,tools:decision)
    answer=gate.progressive_answer(tools)
    assert not answer.listing_ids and '超过你设定的通勤硬上限' in answer.reply
    assert '其余线索仍待核实' not in answer.reply  # Excluded-row gaps aren't remaining work.
    assert '预算、人数和通勤硬上限都保持不变' in answer.reply
    assert '这不是全市场无房' in answer.reply
