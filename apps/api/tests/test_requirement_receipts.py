from types import SimpleNamespace

from api.domain.preferences import PreferencePatch, PreferenceState
from api.services.requirement_receipts import requirement_receipt


def test_receipts_render_business_names_without_changing_canonical_values():
    values=[{"field":"rental_mode","value":"shared","strength":"hard","source_message_id":"m", "evidence_text":"独享单间"},
            {"field":"rental.privacy","value":"private_room","strength":"hard","source_message_id":"m", "evidence_text":"独享单间"}]
    state=PreferenceState.model_validate({"values":values})
    patch=PreferencePatch.model_validate({"base_revision":0,"operations":[{"op":"set",**v} for v in values]})
    before=state.model_dump(mode="json")
    tools=SimpleNamespace(state=state,patch=patch,profile=None,message='独享单间')
    for incomplete in [False,True]:
        text=requirement_receipt(tools,incomplete=incomplete).reply
        assert "合租（租房间）" in text and "独享房间" in text
        assert "private_room" not in text and "shared" not in text
        assert ("未能完成" in text)==incomplete
    assert state.model_dump(mode="json")==before
