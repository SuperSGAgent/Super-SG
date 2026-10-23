import json

import pytest

from api.domain.rental_need_changes import ConversationWireStep
from api.services.conversation_metrics import encode_payload, prompt_schema, timed


def test_compact_payload_keeps_property_names_and_literal_data():
    schema={"title":"Display name","type":"object","properties":{
        "title":{"title":"Field display","type":"string","default":"Title"},
        "data":{"default":{"title":"literal data"},"enum":[{"title":"allowed value"}]}
    },"required":["title"],"additionalProperties":False}
    payload={"response_schema":schema,"quote":"  用户原话 with spaces  "}
    before=json.dumps(payload,ensure_ascii=False)
    compact=json.loads(encode_payload(payload,compact=True))
    assert 'title' not in compact['response_schema']
    assert compact['response_schema']['properties']['title']=={'type':'string','default':'Title'}
    assert compact['response_schema']['properties']['data']==schema['properties']['data']
    assert compact['quote']==payload['quote'] and compact['response_schema']['required']==['title']
    assert compact['response_schema']['additionalProperties'] is False
    assert json.dumps(payload,ensure_ascii=False)==before
    assert encode_payload(payload)==before


def test_generated_schema_validation_constraints_survive_compaction():
    source=ConversationWireStep.model_json_schema();compact=prompt_schema(source)
    assert compact['$defs'].keys()==source['$defs'].keys()
    assert compact['required']==source['required']
    assert len(encode_payload({'response_schema':source},compact=True)) < len(encode_payload({'response_schema':source}))
    for name,definition in source['$defs'].items():
        if 'required' in definition:assert compact['$defs'][name]['required']==definition['required']
        if 'additionalProperties' in definition:assert compact['$defs'][name]['additionalProperties']==definition['additionalProperties']


def test_failed_operations_still_have_monotonic_phase_timing():
    phases=[]
    with pytest.raises(RuntimeError),timed(phases,'model',step=1):raise RuntimeError('test')
    assert len(phases)==1 and phases[0]['phase']=='model' and phases[0]['step']==1
    assert phases[0]['duration_ms']>=0
