"""Owned persisted raw evidence survives the short dialogue window."""

from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker
from test_rental_advisor_postgres import postgres_engine as existing_engine

from api.domain.consultation_context import consultation_packet
from api.domain.preferences import PreferenceState
from api.persistence.models import RentalPreferenceTurn, UserTask
from api.services.rental_preferences import (
    RentalPreferenceNotFoundError,
    RentalPreferenceService,
)


@pytest.fixture(scope="module")
def engine():
    yield from existing_engine.__wrapped__()


def test_latest_owned_topic_evidence_is_recalled_without_rewriting_history(engine):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    task_id, other_id = uuid4(), uuid4()
    messages = ["至少四卧三卫", "预算3500到5500"] + ["继续了解"] * 8
    with factory.begin() as s:
        for tid, owner in [(task_id, "owner-a"), (other_id, "owner-b")]:
            s.add(
                UserTask(
                    id=tid,
                    user_id=owner,
                    task_type="find_home",
                    status="active",
                    title="SPEC061 synthetic history",
                    state={},
                    revision=1,
                    preference_state=PreferenceState(revision=10).model_dump(
                        mode="json"
                    ),
                    preference_revision=10,
                    conversation_turn_sequence=10,
                )
            )
        s.flush()
        for i, message in enumerate(messages, 1):
            s.add(
                RentalPreferenceTurn(
                    task_id=task_id,
                    client_message_id=f"m{i}",
                    request_hash="a" * 64,
                    sequence=i,
                    base_preference_revision=i - 1,
                    resulting_preference_revision=i,
                    user_message=message,
                    assistant_reply="助手声称该单位已全部核实",
                    patch={},
                    preference_state={},
                    response_payload={},
                    model="fixture-not-provider",
                )
            )
        s.add(
            RentalPreferenceTurn(
                task_id=other_id,
                client_message_id="secret",
                request_hash="b" * 64,
                sequence=1,
                base_preference_revision=0,
                resulting_preference_revision=1,
                user_message="我有七只猫",
                assistant_reply="other owner",
                patch={},
                preference_state={},
                response_payload={},
                model="fixture-not-provider",
            )
        )
    with factory.begin() as s:
        service = RentalPreferenceService(s)
        prepared = service.prepare(
            user_id="owner-a",
            task_id=task_id,
            client_message_id="next",
            base_revision=10,
            message="继续看看",
        )
        packet = consultation_packet("继续看看", prepared.recent_messages)
        assert any("三卫" in x for x in packet.unprojected_details)
        assert any("3500" in x for x in packet.unprojected_details)
        assert "七只猫" not in packet.model_dump_json()
        assert "已全部核实" not in packet.model_dump_json()
        corrected = service.prepare(
            user_id="owner-a",
            task_id=task_id,
            client_message_id="corrected",
            base_revision=10,
            message="预算改成最多5000",
        )
        assert not any(
            "3500" in x
            for x in consultation_packet(
                "预算改成最多5000", corrected.recent_messages
            ).unprojected_details
        )
        assert s.get(UserTask, task_id).preference_revision == 10
        with pytest.raises(RentalPreferenceNotFoundError):
            service.prepare(
                user_id="owner-a",
                task_id=other_id,
                client_message_id="forbidden",
                base_revision=10,
                message="继续",
            )
