"""Downgrade safety for strict older readers, without rewriting history."""
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from test_owner_listing_postgres import engine as existing_engine


@pytest.fixture(scope="module")
def engine():
    yield from existing_engine.__wrapped__()


@pytest.mark.parametrize('field', ['budget.target_monthly_sgd', 'household.pets'])
def test_new_persisted_json_blocks_old_strict_reader_downgrade(engine, field):
    script = ScriptDirectory(str(Path(__file__).parents[1] / 'alembic'))
    migration = script.get_revision('20261022_0047').module
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("INSERT INTO user_tasks (id,user_id,task_type,status,title,state,revision,preference_state,preference_revision,conversation_turn_sequence) VALUES (:id,'fixture','find_home','active','Downgrade fixture','{}',1,CAST(:payload AS jsonb),0,0)"),
                {'id': uuid4(), 'payload': '{"values":[{"field":"' + field + '"}]}'})
            with Operations.context(MigrationContext.configure(connection)), pytest.raises(RuntimeError, match='semantic preference JSON'):
                migration.downgrade()
        finally:
            transaction.rollback()


def test_approximate_date_history_fences_old_date_reader(engine):
    script=ScriptDirectory(str(Path(__file__).parents[1]/'alembic'))
    migration=script.get_revision('20261025_0054').module
    with engine.connect() as connection:
        tx=connection.begin()
        try:
            connection.execute(text("INSERT INTO user_tasks (id,user_id,task_type,status,title,state,revision,preference_state,preference_revision,conversation_turn_sequence) VALUES (:id,'fixture','find_home','active','Approximate date compatibility','{}',1,CAST(:payload AS jsonb),0,0)"),
                {'id':uuid4(),'payload':'{"values":[{"value":{"approximate":{"year_month":"2026-11","part":"middle"}}}]}'})
            with Operations.context(MigrationContext.configure(connection)),pytest.raises(RuntimeError,match='approximate move-in history'):
                migration.downgrade()
        finally:tx.rollback()
