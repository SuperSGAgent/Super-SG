import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCENARIOS_PATH = (
    ROOT
    / "specs"
    / "016-rental-assistant-platform-foundation"
    / "golden-scenarios.json"
)


def _load_contract() -> dict:
    return json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))


def test_golden_scenarios_cover_m00_contract() -> None:
    contract = _load_contract()
    scenarios = contract["scenarios"]
    categories = {scenario["category"] for scenario in scenarios}

    assert contract["schema_version"] == "1.0"
    assert contract["data_classification"] == "synthetic_redacted"
    assert len(scenarios) >= 10
    assert {
        "preference_state",
        "eligibility",
        "geo",
        "recommendation",
        "model_release",
        "provider_failure",
        "concurrency",
        "security",
    } <= categories


def test_each_golden_scenario_has_state_decision_and_evidence_contract() -> None:
    scenarios = _load_contract()["scenarios"]
    ids = [scenario["id"] for scenario in scenarios]

    assert len(ids) == len(set(ids))
    for scenario in scenarios:
        assert scenario["input_messages"]
        assert "revision" in scenario["starting_state"]
        assert scenario["expected_patch"]["base_revision"] == scenario["starting_state"]["revision"]
        assert "revision" in scenario["expected_state"]
        assert scenario["expected_decision"] in {
            "eligible",
            "ineligible",
            "needs_confirmation",
        }
        assert scenario["required_evidence"]
        assert scenario["prohibited_outcomes"]


def test_golden_scenarios_are_redacted_and_contain_no_secret_shapes() -> None:
    serialized = json.dumps(_load_contract(), ensure_ascii=False)
    forbidden_patterns = (
        "github" + r"_pat_",
        "gh" + r"o_[A-Za-z0-9]{20,}",
        "s" + r"k-[A-Za-z0-9]{20,}",
        r"Bearer\s+[A-Za-z0-9._-]+",
        r"postgresql(?:\+\w+)?://[^\s\"]+:[^\s\"]+@",
        r"\b[STFG]\d{7}[A-Z]\b",
        r"\b[689]\d{7}\b",
    )

    assert "synthetic" in serialized
    for pattern in forbidden_patterns:
        assert re.search(pattern, serialized, flags=re.IGNORECASE) is None


def test_model_switch_and_stale_result_scenarios_preserve_authoritative_state() -> None:
    scenarios = {item["id"]: item for item in _load_contract()["scenarios"]}
    model_switch = scenarios["turn-boundary-model-switch"]
    stale_result = scenarios["stale-async-result"]

    assert model_switch["starting_state"]["confirmed"] == model_switch["expected_state"]["confirmed"]
    assert model_switch["expected_state"]["switch_boundary"] == "next_turn"
    assert stale_result["expected_state"]["current_snapshot_id"] == "snapshot-r10"
    assert stale_result["expected_state"]["discarded_result"] == "snapshot-r9"
