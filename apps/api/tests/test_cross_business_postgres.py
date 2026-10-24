"""Interleaved businesses cannot share budgets, history, tools or state authority."""

from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_independent_journey_postgres import independent, post, postgres_engine
from test_rental_constraint_fidelity import preference

from api.domain.capability_conversation import CapabilityMessage
from api.domain.preferences import PreferenceState
from api.domain.secondhand import ProductImport
from api.domain.user_tasks import UserTaskCreate
from api.modules.secondhand import secondhand_module
from api.persistence.models import CapabilityTaskState, RentalWorkflowEvent, UserTask
from api.services.capability_conversations import (
    CapabilityConflict,
    run_capability_conversation,
)
from api.services.secondhand import import_product
from api.services.user_tasks import UserTaskService

__all__ = ["independent", "postgres_engine"]


def test_rental_trip_and_buyer_interleaving_preserves_separate_authorities(independent, monkeypatch):
    import api.services.capability_conversations as service
    c = independent
    original_resolver = service.resolve_agent_release_plan

    def admitted(*args, **kw):
        selection = original_resolver(*args, **kw)
        return replace(selection.served, policy={**selection.served.policy, "enabled_capabilities": ["journey", "secondhand"]})

    monkeypatch.setattr(service, "resolve_agent_release_plan", lambda *a, **kw: type("Selection", (), {"served": admitted(*a, **kw)})())
    monkeypatch.setattr("api.modules.journey.plan_journey", lambda *a, **kw: {"status": "needs_resolution"})
    with c.factory.begin() as session:
        rental = UserTaskService(session).create(c.owner, UserTaskCreate(task_type="find_home", title="rental unaffected"))
        market = UserTaskService(session).create(c.owner, UserTaskCreate(task_type="secondhand", title="buyer"))
        rental_payload = PreferenceState(values=(preference("budget.max_monthly_sgd", 1500),
                                                preference("destination.school", "SMU"))).model_dump(mode="json")
        session.get(UserTask, rental.id).preference_state = rental_payload
        offer = import_product(session, owner=c.owner, request=ProductImport(source_id="cross-business",
            title="[TEST ONLY]办公椅", category="chair", source_quote="[TEST ONLY]", asking_price_sgd=80, price_basis="item"))
    c.actions.extend([{"action": "tools", "calls": [
        {"tool": "buyer.update", "query": "办公椅", "category": "chair", "max_price_sgd": 200,
         "evidence_quote": "想买办公椅，总预算200"}, {"tool": "products.search"}]},
        {"action": "answer", "intent": "results", "segments": [
            {"kind": "products", "source": "source-2", "product_ids": [offer["product_id"]]}]}])
    request = CapabilityMessage(message="想买办公椅，总预算200", client_message_id=uuid4().hex, base_revision=0)
    bought = run_capability_conversation(session_factory=c.factory, runtime_class=c.runtime,
        principal=c.principal, task_id=market.id, request=request, module=secondhand_module())
    assert bought["final_answer_valid"] and bought["state"]["max_price_sgd"] == "200"
    c.actions.extend([{"action": "tools", "calls": [
        {"tool": "journey.plan", "origin": "Aljunied MRT", "destination": "SIM"}]},
        {"action": "answer", "reply": "行程端点已保留，尚未查到路线。"}])
    travelled = post(c, "从Aljunied MRT去SIM")
    assert travelled["final_answer_valid"]
    c.actions.append({"action": "answer", "reply": "临时讨论不会改变保存的买家具预算。"})
    after = run_capability_conversation(session_factory=c.factory, runtime_class=c.runtime,
        principal=c.principal, task_id=market.id, module=secondhand_module(), request=CapabilityMessage(
            message="只是问问更贵的，不改预算", client_message_id=uuid4().hex, base_revision=bought["revision"]))
    assert after["state"]["max_price_sgd"] == "200"
    with c.factory() as session:
        assert session.get(UserTask, rental.id).preference_state == rental_payload
        assert session.get(UserTask, market.id).preference_state == {}
        assert session.get(UserTask, c.task).preference_state == {}
        assert session.get(CapabilityTaskState, market.id).module == "secondhand"
        assert session.get(CapabilityTaskState, c.task).module == "journey"
        assert UserTaskService(session).get(c.owner, market.id).conversation_turn_sequence == 2
        before_events = session.scalar(select(func.count()).select_from(RentalWorkflowEvent))
    with pytest.raises(CapabilityConflict, match="WRONG_MODULE"):
        run_capability_conversation(session_factory=c.factory, runtime_class=c.runtime,
            principal=c.principal, task_id=rental.id, request=request, module=secondhand_module())
    monkeypatch.setattr(service, "resolve_agent_release_plan", original_resolver)
    with pytest.raises(CapabilityConflict, match="NOT_ADMITTED"):
        run_capability_conversation(session_factory=c.factory, runtime_class=c.runtime,
            principal=c.principal, task_id=market.id, module=secondhand_module(), request=CapabilityMessage(
                message="停用后不能执行", client_message_id=uuid4().hex, base_revision=after["revision"]))
    with c.factory() as session:
        assert session.scalar(select(func.count()).select_from(RentalWorkflowEvent)) == before_events
    assert not c.actions


def test_new_contexts_block_unsafe_downgrade_without_losing_rows(independent):
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory
    c = independent
    with c.factory.begin() as session:
        session.add(CapabilityTaskState(task_id=c.task, module="journey", version=1, revision=0, payload={}))
    script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
    with (c.factory.kw["bind"].begin() as connection,
          Operations.context(MigrationContext.configure(connection)),
          pytest.raises(RuntimeError, match="Cannot downgrade")):
        script.get_revision("20261024_0050").module.downgrade()
    with c.factory() as session:
        assert session.get(CapabilityTaskState, c.task) is not None
        assert PreferenceState().revision == 0
