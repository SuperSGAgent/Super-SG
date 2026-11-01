"""Preparing questions cannot imply that requested retained choices exist."""
from test_rental_task_lifecycle_v2 import tools_for
from test_task_purpose_v2_binding import proposal

from api.domain.rental_progressive import bind_task_proposal_v2
from api.services.rental_completion import (
    contact_preparation_answer,
    finalize_task_turn,
)


def contact_tools():
    tools = tools_for()
    tools.message = "暂停新找房和路线，保留两项，不足两项说清楚；给我联系前的三个问题。"
    context = bind_task_proposal_v2(proposal("给我联系前的三个问题", "contact_preparation"), message=tools.message)
    fresh = tools.task_state.model_copy(update={"purpose": None, "search_paused": True})
    tools.task_state = fresh.accept_purpose(context, message=tools.message, owned_ids=(),
        owned_context={key: getattr(fresh, key) for key in ("owner_id", "task_id", "message_id", "epoch")})
    return tools


def test_empty_owned_display_history_delivers_honest_source_shortfall_with_questions():
    tools = contact_tools()
    assert not tools.historical_listing_ids
    answer, _, _ = finalize_task_turn(tools, author_failed=True)
    assert "没有已展示房源" in answer.reply
    assert "最短租期" in answer.reply and "每月总费用" in answer.reply
    assert not answer.listing_ids and not answer.citations


def test_contact_builder_does_not_call_undisplayed_read_a_retained_choice():
    from uuid import uuid4
    tools = contact_tools()
    tools.observed_listing_ids.add(uuid4())
    assert "没有已展示房源" in contact_preparation_answer(tools).reply


def test_current_display_does_not_emit_a_false_empty_history_claim():
    from uuid import uuid4
    tools = contact_tools()
    assert "没有已展示房源" not in contact_preparation_answer(tools, displayed_ids=(uuid4(),)).reply


def test_existing_owned_history_does_not_certify_suitability_or_invent_a_count():
    from uuid import uuid4
    tools = contact_tools()
    tools.historical_listing_ids.add(uuid4())
    answer = contact_preparation_answer(tools)
    assert "没有已展示房源" not in answer.reply
    assert "适合你" not in answer.reply and not answer.listing_ids
