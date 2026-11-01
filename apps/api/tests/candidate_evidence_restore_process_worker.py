"""Read actual owned committed source proof in a fresh process; never execute I/O."""
import json
import os
from uuid import UUID

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from api.domain.rental_decision import assessment_is_current
from api.domain.search import restore_server_search_result
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun, UserTask


def main():
    data=json.loads(os.environ['CANDIDATE_EVIDENCE_RESTORE_CASE'])
    engine=create_engine(os.environ['TEST_DATABASE_URL'],connect_args={
        'options':'-csearch_path='+data['schema'],'connect_timeout':2})
    try:
        with Session(engine) as session:
            run=session.scalar(select(RentalWorkflowRun).join(UserTask,UserTask.id==RentalWorkflowRun.task_id).where(
                RentalWorkflowRun.id==UUID(data['run_id']),UserTask.user_id==data['owner'],UserTask.id==UUID(data['task_id'])))
            assert run is not None,'OWNED_RUN_REQUIRED'
            event=session.scalar(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id==run.id,
                RentalWorkflowEvent.event_type=='independent.candidate_source_checkpoint'))
            assert event is not None
            result=restore_server_search_result(event.payload,owner_id=data['owner'],task_id=str(run.task_id))
            row=result.listings[0]
            assert assessment_is_current(row.candidate_assessment,row)
            assert row.candidate_assessment.qualified_monthly_price.amount==2500
            print(json.dumps({'source_current':True,'amount':'2500','model_calls':0,'tool_execution':0}))
    finally:
        engine.dispose()


if __name__=='__main__':
    main()
