"""Search may reuse syntax, never identity-bearing proofs or stale ownership."""
from dataclasses import replace

import pytest

from api.domain import rental_user_choices as choices
from api.domain.renter_actor import bind_renter_actor_context


@pytest.mark.parametrize("reports", [
    ("我不养宠物，不带访客",),
    ("我不抽烟", "假设我会抽烟，不是实际情况"),
    ("我不养宠物", "我养猫，我不养宠物"),
    ("我替妹妹找房，不是我住。她不带访客",),
    ("广告写着‘禁止宠物’，我能和屋主住、共用浴室",),
    ("实际入住的是妹妹，她不煮饭", "更正，实际入住的是弟弟，他需要正常做饭"),
])
def test_complete_literal_projection_and_spans_equal_without_scope(reports):
    expected = choices.project_user_choices(reports)
    clauses = tuple(choices.owned_assertion_clauses(reports[-1]))
    with choices.user_choice_projection_scope():
        assert choices.project_user_choices(reports) == expected
        assert choices.project_user_choices(list(reports)) == expected
        assert tuple(choices.owned_assertion_clauses(reports[-1])) == clauses
        assert tuple(choices.owned_assertion_clauses(reports[-1])) == clauses
        for fact in expected:
            assert reports[fact.report_index][slice(*fact.span)] == fact.quote
    assert choices.project_user_choices(reports) == expected


def test_nested_read_reuses_exact_projection_but_next_read_recomputes(monkeypatch):
    original = choices._uncached_user_choice_evidence
    observed = []

    def count(reports=(), *, actor_context=None):
        observed.append(tuple(reports))
        return original(reports, actor_context=actor_context)

    monkeypatch.setattr(choices, "_uncached_user_choice_evidence", count)
    reports = ("我不带访客",)
    with choices.user_choice_projection_scope():
        first = choices.project_user_choices(reports)
        with choices.user_choice_projection_scope():
            assert choices.project_user_choices(reports) == first
        assert choices.project_user_choices(reports) == first
        choices.project_user_choices((" 我不带访客",))
    assert observed == [reports, (" 我不带访客",)]
    choices.project_user_choices(reports)
    assert observed == [reports, (" 我不带访客",), reports]


def test_clause_and_report_keys_cannot_collide():
    reports = ("clauses", "我不带访客")
    expected = choices.project_user_choices(reports)
    clauses = tuple(choices.owned_assertion_clauses(reports[-1]))
    with choices.user_choice_projection_scope():
        assert tuple(choices.owned_assertion_clauses(reports[-1])) == clauses
        assert choices.project_user_choices(reports) == expected
        assert tuple(choices.owned_assertion_clauses(reports[-1])) == clauses


def test_inherited_actor_proof_is_not_reused_or_normalized_by_cache():
    message = "我不带访客"
    context = bind_renter_actor_context(reports=(message,), current_message=message,
        owned_context={"owner_id": "owner-a", "task_id": "task-a", "epoch": 0, "message_id": "current"})
    expected = choices.project_user_choices((message,), actor_context=context)
    with choices.user_choice_projection_scope():
        assert choices.project_user_choices((message,), actor_context=context) == expected
        corrupt = replace(context, current_message_sha256="0" * 64)
        with pytest.raises(ValueError, match="RENTER_CONTEXT_CURRENT_MESSAGE_MISMATCH"):
            choices.project_user_choices((message,), actor_context=corrupt)
        with pytest.raises(ValueError, match="RENTER_CONTEXT_CURRENT_MESSAGE_MISMATCH"):
            tuple(choices.owned_assertion_clauses(message, actor_context=corrupt))


def test_failed_projection_is_not_cached_and_scope_cleans_up(monkeypatch):
    original = choices._uncached_user_choice_evidence
    seen = 0

    def fail_once(reports=(), *, actor_context=None):
        nonlocal seen
        seen += 1
        if seen == 1:
            raise ValueError("synthetic projection failure")
        return original(reports, actor_context=actor_context)

    monkeypatch.setattr(choices, "_uncached_user_choice_evidence", fail_once)
    with pytest.raises(ValueError, match="synthetic projection failure"), choices.user_choice_projection_scope():
        choices.project_user_choices(("我不带访客",))
    assert choices.project_user_choices(("我不带访客",))
    assert seen == 2
