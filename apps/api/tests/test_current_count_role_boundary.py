"""Frozen independent quantity/persona regression contract. UNEXECUTED; root authorizes later. No SQL/provider."""
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import pytest

from api.domain.preference_evidence_contract import (
 household_evidence_text,
 validate_actual_numeric_evidence,
)
from api.domain.preferences import (
 PreferenceField,
 PreferencePatch,
 PreferenceState,
 apply_preference_patch,
)
from api.domain.renter_actor import (
 DeclarationStatus,
 bind_renter_actor_context,
 renter_declarations,
)

GOLD=Path(__file__).parent/'fixtures'/'source32_household_count_contract.json'
assert hashlib.sha256(GOLD.read_bytes()).hexdigest()=='0ba93ff27807c40f459dd4d6280568b4f1fc673126fbfcb16560c540fa8bd968'
CASES=json.loads(GOLD.read_text())['cases']
IDENTITY={'owner_id':'owner','task_id':'task','epoch':0,'message_id':'current'}
def setup(case):
 message=case['message'];prior=PreferenceState()
 if case['pending_household_question']:prior.consultation.last_question_fields=(PreferenceField.HOUSEHOLD_OCCUPANTS,)
 patch=PreferencePatch(base_revision=0,operations=[{'op':'set','field':'household.occupants','value':case['proposed_value'],'strength':'hard','source_message_id':'current','evidence_text':case['selected_quote']}])
 context=None;owned=None
 if case['context_mode']!='none':
  bound_message='实际入住的是妹妹。一个人入住。'if case['context_mode']=='message_mismatch'else message
  context=bind_renter_actor_context(reports=(bound_message,),current_message=bound_message,owned_context=IDENTITY)
  owned=dict(IDENTITY)
  if case['context_mode']=='owner_mismatch':owned['owner_id']='foreign'
 return prior,patch,context,owned
@pytest.mark.parametrize('case',[c for c in CASES if c['context_mode']not in ('owner_mismatch','message_mismatch')],ids=lambda c:c['id'])
def test_current_count_proof_and_exact_contiguous_dependency(case):
 prior,patch,context,_=setup(case);op=patch.operations[0]
 def check():
  validate_actual_numeric_evidence(op,0,case['message'],pending_question_fields=prior.consultation.last_question_fields,actor_context=context)
  return household_evidence_text(op,case['message'],pending_question_fields=prior.consultation.last_question_fields,actor_context=context)
 if case['admit']:
  evidence=check();assert evidence==case['expected_evidence_text'];assert case['message'][slice(*case['expected_span'])]==evidence
 else:
  with pytest.raises(ValueError):check()
@pytest.mark.parametrize('case',CASES,ids=lambda c:c['id'])
def test_strict_writer_count_without_identity_promotion(case):
 prior,patch,context,owned=setup(case);before=prior.model_dump_json();context_before=asdict(context)if context is not None else None
 if case['coordinated_identity_must_remain_ambiguous']:
  assert any(d.status==DeclarationStatus.AMBIGUOUS for d in renter_declarations(case['message']))
 if case['id']=='P06_genuine_bound_context_stays_identity_blocked':assert context.actor_label is None and context.inheritance_blocked
 def write():return apply_preference_patch(prior,patch,client_message_id='current',user_message=case['message'],proposed_profile=None,strict_proposal=True,actor_context=context,owned_context=owned).state
 if case['admit']:
  state=write();assert len(state.values)==1;value=state.values[0]
  assert value.field==PreferenceField.HOUSEHOLD_OCCUPANTS and value.value==case['proposed_value']
  assert value.evidence_text==case['expected_evidence_text']and list(value.evidence_span)==case['expected_span']
  assert case['message'][slice(*value.evidence_span)]==value.evidence_text
  assert state.profile==prior.profile
 else:
  with pytest.raises(ValueError):write()
 assert prior.model_dump_json()==before
 if context is not None:assert asdict(context)==context_before
