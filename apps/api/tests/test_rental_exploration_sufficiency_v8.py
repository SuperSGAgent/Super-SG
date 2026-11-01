"""Pure bounded-execution counterexamples; no DB, model or route provider."""
from types import SimpleNamespace

from test_candidate_pool import fixture_pool, observed

from api.services.candidate_pool import (
    assess_execution,
    assessment,
    comparison_delivery_status,
    continuation_call,
    record_comparison_coverage,
)


def batch(tools, rows, *, attempted=2, limit=4, offset=0, blocked=None):
    call = SimpleNamespace(listing_ids=tuple(row.listing_id for row in rows),
        limit=limit, offset=offset)
    result = {"coverage": {"candidate_total": len(rows),
        "attempted_ids": [str(row.listing_id) for row in rows[offset:offset + attempted]]},
        "blocked_reason": blocked,
        "continuation": {"available": not blocked and offset + attempted < len(rows),
            "next_offset": offset + attempted}}
    record_comparison_coverage(tools, call, result)
    return call


def allowance(tools, **changes):
    values = {"extended": False, "tools_remaining": 2, "seconds_remaining": 30,
        "tokens_remaining": 20000, "final_author_available": True, "control_allows_work": True}
    return assess_execution(tools, **(values | changes))


def test_real_four_of_four_tool_slots_cannot_become_a_fifth_call_or_fake_enough():
    tools, rows = fixture_pool(11)
    for row in rows[:2]:
        observed(tools, row)
    batch(tools, rows[:4])
    assert allowance(tools, tools_remaining=0, seconds_remaining=19.5).reason == "tool_budget_reserved"
    delivered = comparison_delivery_status(tools)
    assert (delivered.status, delivered.checked_count, delivered.requested_count) == ("partial", 2, 4)
    assert delivered.execution_stop_reason == "tool_budget_reserved"
    assert assessment(tools).stop_reason == "tool_budget_reserved"
    assert delivered.reason == "authorized_worklist_unfinished"


def test_one_existing_slot_continues_same_authorized_tail_not_new_search():
    tools, rows = fixture_pool(4)
    for row in rows[:2]:
        observed(tools, row)
    batch(tools, rows)
    assert allowance(tools, tools_remaining=1).action == "advance"
    call = continuation_call(tools)
    assert call.tool == "commute.compare"
    assert call.listing_ids == tuple(row.listing_id for row in rows[2:])
    assert (call.offset, call.limit) == (0, 2)


def test_completed_authorized_scope_can_finish_without_routing_the_inventory():
    tools, rows = fixture_pool(104)
    for row in rows[:2]:
        observed(tools, row)
    for row in rows[2:4]:
        observed(tools, row, failed=True)
    batch(tools, rows[:4], attempted=4)
    assert assessment(tools).remaining_unmeasured == 100
    assert allowance(tools, tools_remaining=0).reason == "authorized_scope_compared"
    assert comparison_delivery_status(tools).status == "complete"
    assert continuation_call(tools) is None


def test_two_good_numbers_without_authorized_scope_do_not_discharge_the_goal():
    tools, rows = fixture_pool(6)
    for row in rows[:2]:
        observed(tools, row)
    assert comparison_delivery_status(tools).status == "partial"
    assert allowance(tools).action == "advance"


def test_measured_nearer_unknown_price_remains_a_tradeoff_not_a_faster_fit():
    tools, rows = fixture_pool(3)
    for row in rows:
        observed(tools, row)
    rows[2].monthly_rent_sgd = None
    tools.observations[str(rows[2].listing_id)]["reference_minutes"] = 10
    batch(tools, rows, attempted=3)
    status = comparison_delivery_status(tools)
    assert status.status == "partial" and status.reason == "priority_tradeoff_unresolved"
    assert assessment(tools).comparable_reference_options == 2


def test_original_time_tokens_author_and_control_still_bound_continuation():
    tools, rows = fixture_pool(4)
    before = tools.state.model_dump(mode="json")
    batch(tools, rows)
    for changes, reason in [
        ({"seconds_remaining": 19}, "time_budget_reserved_for_answer"),
        ({"tokens_remaining": 9000}, "token_budget_reserved_for_answer"),
        ({"final_author_available": False}, "final_answer_call_reserved"),
        ({"control_allows_work": False}, "control_or_rejection_blocks_discovery"),
    ]:
        gate = allowance(tools, **changes)
        assert gate.action == "compose" and gate.reason == reason
    assert tools.state.model_dump(mode="json") == before


def test_repeated_authorized_tail_finishes_within_search_plus_three_compare_slots():
    """The independently observed HTTP failure:1+1+2 checks,4total tools."""
    tools, rows = fixture_pool(4)
    observed(tools, rows[0])
    batch(tools, rows, attempted=1)
    assert allowance(tools, tools_remaining=2, seconds_remaining=25).action == "advance"
    first_tail = continuation_call(tools)
    assert first_tail.listing_ids == tuple(row.listing_id for row in rows[1:])
    observed(tools, rows[1])
    batch(tools, rows[1:], attempted=1, limit=3)
    # A previously used discovery allowance cannot block this same owned tail.
    gate = allowance(tools, extended=True, tools_remaining=1, seconds_remaining=25)
    assert gate.action == "advance"
    last_tail = continuation_call(tools)
    assert last_tail.listing_ids == tuple(row.listing_id for row in rows[2:])
    assert last_tail.offset == 0 and last_tail.limit == 2
    for row in rows[2:]:
        observed(tools, row)
    batch(tools, rows[2:], attempted=2, limit=2)
    assert allowance(tools, extended=True, tools_remaining=0).action == "compose"
    status = comparison_delivery_status(tools)
    assert (status.status, status.checked_count, status.requested_count) == ("complete", 4, 4)
    assert continuation_call(tools) is None


def test_used_new_discovery_still_blocks_another_new_search_not_current_tail():
    tools, rows = fixture_pool(4)
    for row in rows[:2]:
        observed(tools, row)
    # A completed authorized scope with insufficient usable facts still cannot
    # spend a second new-discovery extension merely because tools remain.
    batch(tools, rows[:1], attempted=1, limit=1)
    rows[1].monthly_rent_sgd = None
    tools.observations[str(rows[1].listing_id)]["reference_minutes"] = 10
    assert continuation_call(tools) is None
    gate = allowance(tools, extended=True, tools_remaining=2, seconds_remaining=25)
    assert gate.action == "compose" and gate.reason == "bounded_comparison_evidence_pending"


def test_repeated_tail_cannot_bypass_exhausted_slots_pause_or_provider_failure():
    tools, rows = fixture_pool(4)
    batch(tools, rows, attempted=1)
    for limits, reason in [
        ({"tools_remaining": 0}, "tool_budget_reserved"),
        ({"control_allows_work": False}, "control_or_rejection_blocks_discovery"),
        ({"seconds_remaining": 19}, "time_budget_reserved_for_answer"),
    ]:
        gate = allowance(tools, extended=True, **limits)
        assert gate.action == "compose" and gate.reason == reason
    batch(tools, rows[1:], attempted=1, blocked="ROUTE.PROVIDER_AUTHENTICATION_FAILED")
    assert continuation_call(tools) is None
    assert comparison_delivery_status(tools).execution_stop_reason == "ROUTE.PROVIDER_AUTHENTICATION_FAILED"


def test_catalog_change_cannot_reuse_old_worklist_completion_or_continue_it():
    tools, rows = fixture_pool(4)
    tools.search_result.projection = SimpleNamespace(catalog_revision="first")
    batch(tools, rows)
    tools.search_result.projection.catalog_revision = "second"
    assert continuation_call(tools) is None
    assert assessment(tools).coverage is None
    assert comparison_delivery_status(tools).requested_count == 0


def test_batch_size_is_not_authorized_worklist_size_or_minimum_four():
    tools, rows = fixture_pool(3)
    batch(tools, rows, attempted=1, limit=3)
    assert comparison_delivery_status(tools).requested_count == 3
    assert continuation_call(tools).limit == 2
    batch(tools, rows[1:], attempted=2, limit=2)
    assert tools.comparison_worklist.checked_count == 3
    assert continuation_call(tools) is None


def test_provider_stop_survives_recovery_status_without_manufactured_success():
    tools, rows = fixture_pool(4)
    batch(tools, rows, attempted=1, blocked="ROUTE.PROVIDER_AUTHENTICATION_FAILED")
    tools.exploration_stop_reason = "ROUTE.PROVIDER_AUTHENTICATION_FAILED"
    status = comparison_delivery_status(tools)
    assert status.status == "partial"
    assert status.execution_stop_reason == "ROUTE.PROVIDER_AUTHENTICATION_FAILED"
    assert continuation_call(tools) is None
    assert assessment(tools).stop_reason == status.execution_stop_reason


def test_known_conflicts_resolve_scope_without_spending_or_fabricating_routes():
    tools, rows = fixture_pool(4)
    for row in rows[:2]:
        observed(tools, row)
    for row in rows[2:]:
        row.hard_failure_reasons = ("occupancy_conflict",)
    call = SimpleNamespace(listing_ids=tuple(row.listing_id for row in rows), limit=4, offset=0)
    record_comparison_coverage(tools, call, {"coverage": {"candidate_total": 2,
        "attempted_ids": [str(row.listing_id) for row in rows[:2]]},
        "excluded_before_measurement": [{"listing_id": str(row.listing_id)} for row in rows[2:]],
        "continuation": {"available": False, "next_offset": 2}})
    status = comparison_delivery_status(tools)
    assert status.status == "complete" and status.checked_count == 2
    assert len(assessment(tools).coverage.excluded_ids) == 2
    assert continuation_call(tools) is None
