from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from api.services.conversation_tool_deadlines import bounded_route_result


def fixture():
    now = datetime.now(UTC)
    return (now, SimpleNamespace(deadline_at=now + timedelta(seconds=20)),
        SimpleNamespace(tool_name="commute.check", status="running",
            started_at=now-timedelta(seconds=8), timeout_ms=7000))


def test_expired_route_result_is_discarded_not_promoted_to_measurement():
    now, run, tool = fixture()
    result = {"status": "succeeded", "route": {"minutes": 31}}
    out = bounded_route_result(run, tool, result, now=now)
    assert out["status"] == "failed" and out["code"] == "TOOL.EXECUTION_TIMEOUT"
    assert "route" not in out
    assert result["status"] == "succeeded"


def test_run_expiry_nonroute_and_in_time_results_keep_normal_workflow_guards():
    now, run, tool = fixture()
    result = {"status": "succeeded"}
    run.deadline_at = now
    assert bounded_route_result(run, tool, result, now=now) is result
    run.deadline_at = now + timedelta(seconds=20)
    tool.tool_name = "preferences.propose"
    assert bounded_route_result(run, tool, result, now=now) is result
    tool.tool_name = "commute.check"
    tool.started_at = now - timedelta(seconds=6)
    assert bounded_route_result(run, tool, result, now=now) is result


def test_late_detail_and_search_are_failed_observations_without_late_facts():
    now, run, tool = fixture()
    for name in ['listings.detail', 'listings.search', 'places.lookup', 'commute.compare', 'journey.plan']:
        tool.tool_name = name
        result = {'status': 'succeeded', 'listing': {'price': 900}, 'listings': [{'price': 900}]}
        out = bounded_route_result(run, tool, result, now=now)
        assert out['status'] == 'failed'
        assert 'listing' not in out and 'listings' not in out
