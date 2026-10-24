from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from test_rental_constraint_fidelity_postgres import engine, inventory

from api.domain.advisor_ranking import rank_search_result
from api.domain.preferences import PreferenceState, PreferenceValue
from api.persistence.models import ListingObservation
from api.services.rental_search import search_request_for_preferences
from api.services.search import search_listings

__all__ = ["engine", "inventory"]


def test_bedroom_bonus_changes_real_query_order_without_lowering_hard_minimum(inventory):
    state = PreferenceState(values=tuple(PreferenceValue(field=field, value=value, strength=strength,
        source_message_id="test", evidence_text="two bedrooms minimum, three preferred")
        for field, value, strength in (("bedrooms.minimum", 2, "hard"), ("bedrooms.preferred", 3, "soft"))))
    with Session(inventory) as session:
        original = session.scalars(select(ListingObservation).where(ListingObservation.bedrooms == 2)).first()
        copied = {c.key: getattr(original, c.key) for c in ListingObservation.__table__.columns if c.key not in {"id", "created_at"}}
        observation = ListingObservation(**copied)
        observation.observed_at = datetime.now(UTC) + timedelta(seconds=1)
        observation.bedrooms = 3
        session.add(observation)
        session.flush()
        request = search_request_for_preferences(state).model_copy(update={"limit": 100})
        result = rank_search_result(state, search_listings(session, request))
        assert result.total == 59
        assert all(r.bedrooms >= 2 for r in result.listings)
        assert result.listings[0].observation_id == observation.id
        assert any(r.bedrooms == 2 for r in result.listings)
        session.rollback()


@pytest.mark.parametrize("marker", ["bedrooms.preferred", "commute.recurring_schedule", "selected_commute_coverage"])
def test_new_json_blocks_downgrade_to_old_strict_readers(engine, marker):
    migration = ScriptDirectory(str(Path(__file__).parents[1] / "alembic")).get_revision("20261024_0048").module
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("INSERT INTO user_tasks (id,user_id,task_type,status,title,state,revision,preference_state,preference_revision,conversation_turn_sequence) VALUES (:id,'fixture','find_home','active','SPEC077 downgrade fixture','{}',1,CAST(:payload AS jsonb),0,0)"),
                {"id": uuid4(), "payload": '{"' + marker + '":null}'})
            with Operations.context(MigrationContext.configure(connection)), pytest.raises(RuntimeError, match="SPEC077"):
                migration.downgrade()
        finally:
            transaction.rollback()


def test_mean_route_json_blocks_downgrade_to_old_reader(engine):
    migration = ScriptDirectory(str(Path(__file__).parents[1] / "alembic")).get_revision("20261024_0049").module
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("INSERT INTO user_tasks (id,user_id,task_type,status,title,state,revision,preference_state,preference_revision,conversation_turn_sequence) VALUES (:id,'fixture','find_home','active','SPEC078 fixture','{}',1,CAST(:payload AS jsonb),0,0)"),
                {"id": uuid4(), "payload": '{"kind":"route_mean"}'})
            with Operations.context(MigrationContext.configure(connection)), pytest.raises(RuntimeError, match="SPEC078"):
                migration.downgrade()
        finally:
            transaction.rollback()
