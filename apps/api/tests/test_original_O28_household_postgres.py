"""The original failed whole household proposal must survive HTTP/SQL/replay."""
from copy import deepcopy

from test_conversation_agent_postgres import postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_original_compositional_need_grammar_postgres import (
    test_original_complete_http_saves_and_cold_replay_is_inert as check_original,
)
from test_original_O28_repair_contract import original
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401


def test_original_mother_daughter_household_http_cold_and_inert_replay(agent, monkeypatch):  # noqa: F811
    row = original('O2', 0)
    check_original(agent, monkeypatch, {
        'id': 'O2_original_household',
        'complete_user_message': row['message'],
        'initial_proposal': deepcopy(row['proposals'][0]),
        'expected_after_repair': {
            'household.occupants': 2,
            'budget.max_monthly_sgd': 2700,
            'cooking.required': False,
            'policy.visitors': 'not_required',
        },
    })
