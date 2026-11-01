"""Current-call reset versus cumulative snapshot semantics, owned ordered records."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_task_reset_restore_proof import setup_case

from api.domain.rental_progressive import RentalWorkNode
from api.services import rental_task_lifecycle as lifecycle


@pytest.mark.parametrize('sequence,accepted',[
    (((True,True),(False,True)),True),
    (((False,False),(True,True),(False,True)),True),
    (((False,True),(True,True)),False),
    (((True,False),),False),
    (((True,True),(False,False)),False),
])
def test_owned_reset_proof_accumulates_in_execution_order(monkeypatch,sequence,accepted):
    tools,run,session,calls,data,rows=setup_case(monkeypatch)
    template=deepcopy(rows[0].result)
    rows.clear();nodes=[]
    for index,(current_reset,cumulative_reset) in enumerate(sequence):
        result=deepcopy(template)
        result['context_reset']=current_reset
        result['_rental_observation']['fields']['context_reset']=cumulative_reset
        row=SimpleNamespace(id=uuid4(),status='succeeded',tool_name='preferences.propose',
            parameters={'step':index},result=result)
        rows.append(row)
        nodes.append(RentalWorkNode(node_id=str(index),tool='preferences.propose',
            parameters_sha256=lifecycle.digest(row.parameters),tool_run_id=str(row.id),
            source_id=str(index),status='succeeded'))
    data['state']['nodes']=[node.model_dump(mode='json') for node in nodes]
    if accepted:
        assert lifecycle.restore_checkpoint(session,None,run,tools)
        assert calls[0][0]=='draft'
        assert calls[0][1]['actor_context'].reports==(tools.message,)
        assert [call[1] for call in calls[1:]]==list(map(str,range(len(sequence))))
        assert tools.context_reset and tools.user_reports==(tools.message,)
        assert run.tool_calls_used==len(sequence) and tools.task_state.total_tokens==73
    else:
        with pytest.raises(ValueError,match='TASK.CHECKPOINT_RESET_PROOF_INVALID'):
            lifecycle.restore_checkpoint(session,None,run,tools)
        assert calls==[] and run.tool_calls_used==0
