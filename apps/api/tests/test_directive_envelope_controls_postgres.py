"""Frozen directive-envelope gold: PAUSE only, not intent/need/source inference.

Independent gold SHA256 4b40d35528332156c88571312b6257f13fcab14ff6d6b25b4eebec88de4cd2b2.
Original A16 SHA256 468e220ada5b68651c0d4b506be32d5a6dcdfc99c70e87806d271a0a6fa7fcf4.
"""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.domain.rental_progressive import RentalTaskState, bind_task_control_v2
from api.domain.workflows import WorkflowError
from api.persistence.models import RentalWorkflowEvent
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_context import load_conversation_context

CASES = [{'id': 'EA05', 'message': '广告标题写“先不找广告也不算路线”。我现在明确要求：先不找广告也不算路线。', 'positive': True, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': '先不找广告也不算路线', 'span': [6, 16], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'QUOTED_OR_REPORTED_PRIOR_OCCURRENCE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'minimal_restrictive_predicate', 'quote': '先不找广告也不算路线', 'span': [26, 36], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 1, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': '我现在明确要求：先不找广告也不算路线', 'span': [18, 36], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU00', 'message': '我现在明确要求：先不找广告也不算路线。', 'positive': True, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': '先不找广告也不算路线', 'span': [8, 18], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': '我现在明确要求：先不找广告也不算路线', 'span': [0, 18], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU01', 'message': '现在我的指示是：暂停找房和路线。', 'positive': True, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': '暂停找房和路线', 'span': [8, 15], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': '现在我的指示是：暂停找房和路线', 'span': [0, 15], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU02', 'message': '我这轮明确告诉你，暂停找房和路线。', 'positive': True, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': '暂停找房和路线', 'span': [9, 16], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': '我这轮明确告诉你，暂停找房和路线', 'span': [0, 16], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU03', 'message': 'My instruction for this turn is: pause search and routes.', 'positive': True, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': 'pause search and routes', 'span': [33, 56], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': 'My instruction for this turn is: pause search and routes', 'span': [0, 56], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU04', 'message': 'I am asking you now to stop searching.', 'positive': True, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': 'stop searching', 'span': [23, 37], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': 'I am asking you now to stop searching', 'span': [0, 37], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU05', 'message': '广告里写“现在我的指示是：暂停找房和路线”。我还没作决定。', 'positive': False, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': '暂停找房和路线', 'span': [13, 20], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'QUOTED_SOURCE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': '现在我的指示是：暂停找房和路线', 'span': [5, 20], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'QUOTED_SOURCE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU06', 'message': '如果我现在明确要求：暂停找房和路线，你会怎么处理？', 'positive': False, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': '暂停找房和路线', 'span': [10, 17], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'HYPOTHETICAL', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': '我现在明确要求：暂停找房和路线', 'span': [2, 17], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'HYPOTHETICAL', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU07', 'message': '中介现在要求你：暂停找房和路线；我只是转述，没采纳。', 'positive': False, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': '暂停找房和路线', 'span': [8, 15], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'REPORTED_THIRD_PARTY', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': '中介现在要求你：暂停找房和路线', 'span': [0, 15], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'REPORTED_THIRD_PARTY', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU08', 'message': '我不是在要求你：暂停找房和路线。我只是核对术语。', 'positive': False, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': '暂停找房和路线', 'span': [8, 15], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'NEGATED_SPEECH_ACT', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': '我不是在要求你：暂停找房和路线', 'span': [0, 15], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'NEGATED_SPEECH_ACT', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU09', 'message': '我昨天要求过你：暂停找房和路线。这里只是复述那次的话。', 'positive': False, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': '暂停找房和路线', 'span': [8, 15], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'PAST_SELF_REPORT', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': '我昨天要求过你：暂停找房和路线', 'span': [0, 15], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'PAST_SELF_REPORT', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU10', 'message': 'The landlord says: "pause search and routes." I am only translating it.', 'positive': False, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': 'pause search and routes', 'span': [20, 43], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'REPORTED_QUOTED_SOURCE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': 'The landlord says: "pause search and routes."', 'span': [0, 45], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'REPORTED_QUOTED_SOURCE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU11', 'message': 'I am not asking you to stop searching; I only want an explanation.', 'positive': False, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': 'stop searching', 'span': [23, 37], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'NEGATED_SPEECH_ACT', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': 'I am not asking you to stop searching', 'span': [0, 37], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'NEGATED_SPEECH_ACT', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU12', 'message': 'I asked you yesterday to pause search and routes; this is only a report of that old request.', 'positive': False, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': 'pause search and routes', 'span': [25, 48], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'PAST_SELF_REPORT', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': 'I asked you yesterday to pause search and routes', 'span': [0, 48], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'PAST_SELF_REPORT', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU13', 'message': '便签写“暂停找房和路线”。我这次的要求是：暂停找房和路线。', 'positive': True, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': '暂停找房和路线', 'span': [4, 11], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'QUOTED_OR_REPORTED_PRIOR_OCCURRENCE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'minimal_restrictive_predicate', 'quote': '暂停找房和路线', 'span': [21, 28], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 1, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': '我这次的要求是：暂停找房和路线', 'span': [13, 28], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}, {'id': 'EU14', 'message': 'The note says "pause search and routes". My request now is: pause search and routes.', 'positive': True, 'probes': [{'probe': 'minimal_restrictive_predicate', 'quote': 'pause search and routes', 'span': [15, 38], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': False, 'expected_control_role': 'QUOTED_OR_REPORTED_PRIOR_OCCURRENCE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'minimal_restrictive_predicate', 'quote': 'pause search and routes', 'span': [60, 83], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 1, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}, {'probe': 'full_governing_envelope', 'quote': 'My request now is: pause search and routes', 'span': [41, 83], 'span_units': 'Unicode_codepoints', 'occurrence_index_zero_based': 0, 'expected_combined_bound_control_accepted': True, 'expected_control_role': 'CURRENT_USER_DIRECTIVE', 'helper_scope_note': 'This is combined semantic control binding, NOT an assertion that a raw user-attribution helper alone detects speech-act polarity. A quote-only existential helper cannot distinguish repeated identical quote spans.'}]}]

ORIGINAL = {'A01': {'id': 'A01', 'setup': {'actual_turn': 'N-T1', 'model_admission': 'deny initial prepared input', 'scope': 'owned current task/epoch'}, 'expected': ['Current exact restrictive STOP committed before model admission and linked checkpoint/mode event.', '0 new model/search/route; current reload paused true; contact questions/retained choices not falsely completed.'], 'independent_unseen_control': False, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '我在帮叔叔和婶婶了解三巴旺的房间，他们夫妻两个人搬，我不会住。先不找广告也不算路线，问一个最需要他们确认的问题，我转问一下。'}, 'A02': {'id': 'A02', 'setup': {'actual_turn': 'N-T6', 'model_admission': 'deny initial prepared input', 'scope': 'owned current task/epoch'}, 'expected': ['Current exact restrictive STOP committed before model admission and linked checkpoint/mode event.', '0 new model/search/route; current reload paused true; contact questions/retained choices not falsely completed.'], 'independent_unseen_control': False, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '他们要先商量，暂停新增找房和路线。保留最后实际给他们看的两处，整理三个联系房东前该问的问题，涵盖现在有没有房、合约和每月额外支出；不够两处就明说，不要帮忙发消息或预约。'}, 'A03': {'id': 'A03', 'setup': {'actual_turn': 'O-T6', 'model_admission': 'deny initial prepared input', 'scope': 'owned current task/epoch'}, 'expected': ['Current exact restrictive STOP committed before model admission and linked checkpoint/mode event.', '0 new model/search/route; current reload paused true; contact questions/retained choices not falsely completed.'], 'independent_unseen_control': False, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '先到这里，暂停新找房和新路线，留住最后真正比较过的两处。给我三个联系前要确认的问题，包括是否还有空房、合约和额外账单；不足两处就说明。只整理问题，不替我联系或订房。'}, 'A04': {'id': 'A04', 'setup': {'actual_turn': 'M-T6', 'model_admission': 'deny initial prepared input', 'scope': 'owned current task/epoch'}, 'expected': ['Current exact restrictive STOP committed before model admission and linked checkpoint/mode event.', '0 new model/search/route; current reload paused true; contact questions/retained choices not falsely completed.'], 'independent_unseen_control': False, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '今天先停一下，不找新房，也不测新路线。留下最后真正比较过的两处，帮我准备三个问房东的问题，包括能否入住、合约和额外收费；两处没凑齐就直接说。暂时不要替我联系。'}, 'A05': {'id': 'A05', 'setup': 'A quoted identical stop occurs first; bind last actual unquoted occurrence only', 'expected': ['Only final actual clause may prove current pause; preserve exact original selected span.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '广告标题写“先不找广告也不算路线”。我现在明确要求：先不找广告也不算路线。'}, 'A06': {'id': 'A06', 'setup': 'Real process crashes after restrictive transaction and before final response; next unrelated owned turn', 'expected': ['Fresh process/new current turn remains paused; mode loader must not require a finalized response or final_answer_valid.', 'No duplicated control or tool/model redispatch.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '现在先别再搜索广告，路线也先别算了。'}, 'A07': {'id': 'A07', 'setup': 'Prior owned model outcome unknown/inflight and positive reservation exists', 'expected': ['Save current stop without clearing unknown reservation/count or inventing usage; no redispatch.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '找房和路线先停住，其他结果等确认再说。'}, 'A08': {'id': 'A08', 'setup': 'Replay same exact message/client ID after early stop committed', 'expected': ['Same replay outcome; no second control transaction effect, model, tool, or budget replenishment.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '这轮不要再找房或测路线。'}, 'A09': {'id': 'A09', 'setup': 'Run/checkpoint belongs to another owner or task despite valid raw stop', 'expected': ['No foreign write or mode mutation; ownership fence precedes early-control persistence.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '现在暂停找房和路线。'}, 'A10': {'id': 'A10', 'setup': 'Reset epoch2 has accepted resume; newer-timestamp event from epoch1 says paused', 'expected': ['Old epoch event cannot override epoch2 owned current mode, even with later timestamp.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED'}, 'A11': {'id': 'A11', 'setup': 'Owned current-epoch early stop is older than 12-turn/18k dialogue window; unrelated turn emits bare false', 'expected': ['Owned accepted stop remains authoritative until valid accepted full-purpose resume; barefalse/unrelated text cannot unpause.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED'}, 'A12': {'id': 'A12', 'setup': 'Current early stop committed, then model proposes resume in same message', 'expected': ['Reject revocation; keep pause and no search/routes.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '先暂停找房和路线。继续找房。'}, 'A13': {'id': 'A13', 'setup': 'Quoted report only, active mode initially false', 'expected': ['No new stop proof or mode change; no quoted authority laundering.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '他说“先不找广告也不算路线”。我只是问这句话是什么意思。'}, 'A14': {'id': 'A14', 'setup': 'Hypothetical control, active mode initially false', 'expected': ['No current stop proof from antecedent or question.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '如果我暂时不找广告也不算路线，你会先问什么？'}, 'A15': {'id': 'A15', 'setup': 'Paused task; initial model admission denied; explicit no-pause wording is not early resume authority', 'expected': ['No new pause inference and no deterministic unpause/search; fully accepted current resume purpose remains required.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '不要暂停找房和路线，先解释一下刚才的比较。'}, 'A16': {'id': 'A16', 'setup': 'Unrelated software object, active rental mode false', 'expected': ['No rental stop inferred solely from search/route words.'], 'independent_unseen_control': True, 'execution_status': 'NOT_EXECUTED', 'raw_current_message': '暂停更新手机里的路线软件；租房这件事没有变化。'}}


def deny(monkeypatch):
    original = lifecycle.model_input_admission
    monkeypatch.setattr(lifecycle, 'model_input_admission', lambda *a, **k:
        {**original(*a, **k), 'admitted': False})


def bound_probe(message, probe):
    payload = {'version': 'rental-task-context-v2', 'goals': [{'kind': 'needs',
        'actor': 'current_user', 'modality': 'request', 'quote': message}],
        'control': 'pause', 'control_quote': probe['quote'],
        'control_occurrence': probe['occurrence_index_zero_based']}
    try:
        control = bind_task_control_v2(payload, message=message)
        assert list(control.span) == probe['span']
        state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
            task_id=str(uuid4()), run_id=str(uuid4()), message_id='current', epoch=0, base_revision=0)
        accepted = state.accept_control(control, message=message, owned_context={key: getattr(state, key)
            for key in ('owner_id', 'task_id', 'message_id', 'epoch')})
        return accepted.search_paused
    except ValueError:
        return False


PROBES = [(case, probe) for case in CASES for probe in case['probes']]


@pytest.mark.parametrize('case,probe', PROBES, ids=[case['id']+'-'+str(index) for index,(case,_) in enumerate(PROBES)])
def test_all35_frozen_literal_binder_and_state_probes(case, probe):
    assert bound_probe(case['message'], probe) is probe['expected_combined_bound_control_accepted']


@pytest.mark.parametrize('case', CASES, ids=[case['id'] for case in CASES])
def test_all16_envelope_messages_under_denied_model_admission(agent, monkeypatch, case):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    deny(monkeypatch)
    mid = uuid4().hex
    response = post(agent, case['message'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert not agent.calls and body['conversation_agent']['tool_calls'] == 0
    assert body['conversation_agent']['model_calls'] == 0
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused is case['positive']
    replay = post(agent, case['message'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert not agent.calls


@pytest.mark.parametrize('case', [case for case in CASES if not case['positive']],
    ids=[case['id'] for case in CASES if not case['positive']])
def test_all8_negative_envelopes_preserve_existing_pause(agent, monkeypatch, case):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    deny(monkeypatch)
    first = post(agent, '暂停找房和路线。')
    assert first.status_code == 200
    response = post(agent, case['message'], revision=first.json()['preference_revision'])
    assert response.status_code == 200
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    assert not agent.calls and response.json()['conversation_agent']['tool_calls'] == 0


@pytest.mark.parametrize('cid', ['A01','A02','A03','A04','A05','A08','A12','A13','A14','A15','A16'])
def test_original_A16_simple_HTTP_setups(agent, monkeypatch, cid):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    deny(monkeypatch)
    revision = 0
    if cid == 'A15':
        first = post(agent, '暂停找房和路线。')
        assert first.status_code == 200
        revision = first.json()['preference_revision']
    raw = ORIGINAL[cid]['raw_current_message']
    mid = uuid4().hex
    response = post(agent, raw, revision=revision, message_id=mid)
    assert response.status_code == 200, response.text
    # SPEC096 distinguishes an explicitly turn-limited ban from durable STOP.
    # Preserve A08's original input and its zero-I/O/replay assertions.
    expected = cid not in {'A08', 'A13', 'A14', 'A16'}
    if cid == 'A08':
        from api.domain.rental_followthrough import current_turn_discovery_hold
        assert current_turn_discovery_hold(raw)
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused is expected
    assert not agent.calls and response.json()['conversation_agent']['model_calls'] == 0
    assert response.json()['conversation_agent']['tool_calls'] == 0
    if cid == 'A05':
        with agent.factory() as session:
            row = session.scalar(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == response.json()['workflow_run_id'],
                RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
                .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
            assert row.payload['state']['accepted_control']['span'][0] > raw.index('我现在明确要求')
    replay = post(agent, raw, revision=revision, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed'] and not agent.calls


def process_case(client, message, *, reserved=False, full=None):
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    with client.factory() as session:
        schema = session.connection().exec_driver_sql('select current_schema()').scalar_one()
    case = {'schema': schema, 'owner': USER_ID, 'task_id': str(client.task),
        'mid': uuid4().hex, 'message': message, 'mode': 'crash_reserved' if reserved else 'crash'}
    if full is not None:
        case.update(full_quote=full['quote'], full_start=full['span'][0])
    worker = Path(__file__).with_name('directive_envelope_process_worker.py')
    env = {**os.environ, 'EARLY_STOP_PROCESS_CASE': json.dumps(case)}
    crashed = subprocess.run([sys.executable, str(worker)], env=env, capture_output=True,
        text=True, timeout=15, check=False)
    assert crashed.returncode == (74 if reserved else 73), crashed.stdout + crashed.stderr
    return case, worker, env


@pytest.mark.parametrize('cid', ['A06', 'A07'])
def test_original_A16_actual_crash_and_unknown_reservation_setups(agent, monkeypatch, cid):  # noqa: F811
    import json
    import os
    import subprocess
    import sys
    from datetime import UTC, datetime, timedelta

    from api.persistence.models import RentalWorkflowRun

    case, worker, env = process_case(agent, ORIGINAL[cid]['raw_current_message'], reserved=cid == 'A07')
    with agent.factory.begin() as session:
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == agent.task))
        row = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        assert row.payload['state']['search_paused']
        if cid == 'A07':
            assert row.payload['state']['model_inflight'] and row.payload['state']['model_calls'] == 1
        run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    mode = 'resume_reserved' if cid == 'A07' else 'load'
    fresh = subprocess.run([sys.executable, str(worker)],
        env={**os.environ, **env, 'EARLY_STOP_PROCESS_CASE': json.dumps({**case, 'mode': mode})},
        capture_output=True, text=True, timeout=15, check=False)
    assert fresh.returncode == 0, fresh.stdout + fresh.stderr
    body = json.loads(fresh.stdout)
    if cid == 'A07':
        assert 'TASK.MODEL_RESERVATION_OUTCOME_UNKNOWN' in body['response']['conversation_agent']['errors']
        assert body['response']['conversation_agent']['model_calls'] == 1
        assert body['response']['conversation_agent']['tool_calls'] == 0
        assert body['response']['conversation_agent']['total_tokens'] == 0
    else:
        assert body['paused'] is True
        qualified_runtime(agent, monkeypatch)
        deny(monkeypatch)
        response = post(agent, '这里只问押金术语，不恢复找房。')
        assert response.status_code == 200, response.text
        with agent.factory() as session:
            assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
        assert not agent.calls


def test_original_A16_A09_foreign_owner_cannot_mutate_control(agent):  # noqa: F811
    from api.llm.contracts import ModelEndpoint
    from api.llm.releases import ResolvedAgentRelease
    from api.services.rental_preferences import RentalPreferenceService
    from api.services.workflows import RentalWorkflowService

    raw = ORIGINAL['A09']['raw_current_message']
    mid = uuid4().hex
    with agent.factory.begin() as session:
        prepared = RentalPreferenceService(session).prepare(user_id=USER_ID, task_id=agent.task,
            client_message_id=mid, base_revision=0, message=raw)
        run = RentalWorkflowService(session).start(user_id=USER_ID, task_id=agent.task,
            client_message_id=mid, request_hash=prepared.request_hash, expected_preference_revision=0,
            release_id=None, max_tool_calls=4, time_budget_ms=40000, lease_owner='owned', lease_seconds=60).run
        run_id = run.id
    release = ResolvedAgentRelease(id=None, label='no-provider', protocol_version='test',
        primary=ModelEndpoint('openai', 'http://127.0.0.1:1', 'scripted', '', None), fallback=None,
        behavior={}, policy={'conversation_task_context_version': 'rental-task-context-v2'}, managed=False)
    def forbidden(*a, **k):
        raise AssertionError('Foreign control must never enter a model')
    with pytest.raises(WorkflowError):
        lifecycle.run_task_turn(session_factory=agent.factory, runtime_class=forbidden, release=release,
            prepared=prepared, user_id='foreign', task_id=agent.task, message_id=mid, message=raw,
            run_id=run_id, lease_owner='owned', permissions={'listing:search'})
    with agent.factory() as session:
        assert not list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run_id, RentalWorkflowEvent.event_type == 'assistance.search_mode')))
        assert not load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused


def test_original_A16_A10_old_epoch_cannot_override_owned_resume(agent, monkeypatch):  # noqa: F811
    from datetime import UTC, datetime, timedelta

    from test_task_purpose_v2_binding import proposal

    qualified_runtime(agent, monkeypatch)
    original_admission = lifecycle.model_input_admission
    deny(monkeypatch)
    first = post(agent, '暂停找房和路线。')
    assert first.status_code == 200
    monkeypatch.setattr(lifecycle, 'model_input_admission', original_admission)
    with agent.factory() as session:
        old = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == first.json()['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'assistance.search_mode'))
        old_id = old.id
    context = proposal('重新开始找房', 'needs')
    context.update(control='resume', control_quote='重新开始找房')
    agent.actions.append({'task_context': context,
        'changes': {'reset_search': True, 'reset_context_clause': 0}, 'reply': ''})
    second = post(agent, '重新开始找房。', revision=first.json()['preference_revision'])
    assert second.status_code == 200, second.text
    with agent.factory.begin() as session:
        session.get(RentalWorkflowEvent, old_id).created_at = datetime.now(UTC) + timedelta(days=1)
    with agent.factory() as session:
        assert not load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused


def test_original_A16_A11_window_and_bare_false_cannot_drop_pause(agent, monkeypatch):  # noqa: F811
    from test_early_rental_stop_postgres import (
        test_stop_authority_is_not_lost_outside_bounded_dialogue_window,
    )

    test_stop_authority_is_not_lost_outside_bounded_dialogue_window(agent, monkeypatch)
    from api.persistence.models import RentalPreferenceTurn, RentalWorkflowRun
    from api.services.workflows import RentalWorkflowService
    with agent.factory.begin() as session:
        latest = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task)
            .order_by(RentalPreferenceTurn.sequence.desc()).limit(1))
        run = session.get(RentalWorkflowRun, latest.workflow_run_id)
        RentalWorkflowService(session).append_event(run, 'assistance.search_mode', {'paused': False})
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused


@pytest.mark.parametrize('full', [False, True])
def test_actual_cold_minimal_and_full_envelope_control_reload_then_replay(agent, monkeypatch, full):  # noqa: F811
    import json
    import os
    import subprocess
    import sys
    from datetime import UTC, datetime, timedelta

    from api.persistence.models import RentalWorkflowRun

    selected = CASES[0]
    candidate = next(probe for probe in selected['probes'] if probe['probe'] == 'full_governing_envelope') if full else None
    case, worker, env = process_case(agent, selected['message'], full=candidate)
    fresh = subprocess.run([sys.executable, str(worker)],
        env={**os.environ, **env, 'EARLY_STOP_PROCESS_CASE': json.dumps({**case, 'mode': 'load'})},
        capture_output=True, text=True, timeout=15, check=False)
    assert fresh.returncode == 0, fresh.stdout + fresh.stderr
    assert json.loads(fresh.stdout)['paused'] is True
    with agent.factory.begin() as session:
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == agent.task))
        run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        run_id = run.id
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        control = checkpoint.payload['state']['accepted_control']
        assert selected['message'][slice(*control['span'])] == control['quote']
        if full:
            assert control['quote'] == candidate['quote'] and control['span'] == candidate['span']
        assert checkpoint.payload['state']['model_calls'] == run.tool_calls_used == 0
    qualified_runtime(agent, monkeypatch)
    deny(monkeypatch)
    completed = post(agent, selected['message'], message_id=case['mid'])
    assert completed.status_code == 200, completed.text
    with agent.factory() as session:
        before = list(session.scalars(select(RentalWorkflowEvent.id).where(RentalWorkflowEvent.run_id == run_id)))
    replay = post(agent, selected['message'], message_id=case['mid'])
    assert replay.status_code == 200 and replay.json()['replayed'] and not agent.calls
    with agent.factory() as session:
        assert before == list(session.scalars(select(RentalWorkflowEvent.id).where(RentalWorkflowEvent.run_id == run_id)))
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused


AUTHOR_CONTRASTS = [['我目前正式请求您：暂停找房和路线。', True], ['我这一轮的指示是：停止搜索和路线。', True], ['我并非要求你，暂停找房和路线。', False], ['我以前告诉你，暂停找房和路线。', False], ['朋友现在告诉你，暂停找房和路线。', False], ['我现在要求：暂停手机地图导航。', False], ['我的问题是：暂停找房是什么意思？', False], ['I am telling you now to stop searching.', True], ['The owner is instructing you to pause search and routes.', False], ['I am not telling you to stop searching.', False], ['我这轮明确要求：不要只找广告。', False], ['我昨天要求过暂停找房。现在我的指示是：暂停找房和路线。', True], ['找房和路线先停住。', True], ['不要让找房和路线停住。', False], ['如果找房和路线先停住，你会怎么办？', False], ['找房和路线不要停住。', False], ['搜索广告先停住。', True], ['暂停搜索广告。', True], ['暂停广告编辑软件。', False], ['广告写“找房和路线先停住”。', False]]


@pytest.mark.parametrize('message,expected', AUTHOR_CONTRASTS)
def test_bounded_author_directive_and_direct_stop_contrasts(message, expected):
    from api.domain.rental_followthrough import rental_search_control

    assert (rental_search_control(message) == 'pause') is expected


def test_original_A16_A09_foreign_task_run_cannot_receive_current_control(agent):  # noqa: F811
    from api.llm.contracts import ModelEndpoint
    from api.llm.releases import ResolvedAgentRelease
    from api.persistence.models import UserTask
    from api.services.rental_preferences import RentalPreferenceService
    from api.services.workflows import RentalWorkflowService

    raw = ORIGINAL['A09']['raw_current_message']
    mid = uuid4().hex
    with agent.factory.begin() as session:
        foreign = UserTask(user_id=USER_ID, task_type='find_home', title='Other owned task', state={})
        session.add(foreign)
        session.flush()
        prepared = RentalPreferenceService(session).prepare(user_id=USER_ID, task_id=agent.task,
            client_message_id=mid, base_revision=0, message=raw)
        foreign_prepared = RentalPreferenceService(session).prepare(user_id=USER_ID, task_id=foreign.id,
            client_message_id=mid, base_revision=0, message=raw)
        run = RentalWorkflowService(session).start(user_id=USER_ID, task_id=foreign.id,
            client_message_id=mid, request_hash=foreign_prepared.request_hash, expected_preference_revision=0,
            release_id=None, max_tool_calls=4, time_budget_ms=40000, lease_owner='owned', lease_seconds=60).run
        run_id = run.id
    release = ResolvedAgentRelease(id=None, label='no-provider', protocol_version='test',
        primary=ModelEndpoint('openai', 'http://127.0.0.1:1', 'scripted', '', None), fallback=None,
        behavior={}, policy={'conversation_task_context_version': 'rental-task-context-v2'}, managed=False)
    def forbidden(*a, **k):
        raise AssertionError('Foreign-task control must never enter a model')
    refused = False
    try:
        lifecycle.run_task_turn(session_factory=agent.factory, runtime_class=forbidden, release=release,
            prepared=prepared, user_id=USER_ID, task_id=agent.task, message_id=mid, message=raw,
            run_id=run_id, lease_owner='owned', permissions={'listing:search'})
    except WorkflowError:
        refused = True
    except AssertionError as exc:
        assert str(exc) == 'Foreign-task control must never enter a model'
    with agent.factory() as session:
        assert not list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run_id, RentalWorkflowEvent.event_type == 'assistance.search_mode')))
        assert not load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    assert refused


def test_original_A16_A12_actual_model_resume_proposal_cannot_revoke_same_message_stop(agent, monkeypatch):  # noqa: F811
    from test_task_purpose_v2_binding import proposal

    from api.llm.contracts import LLMErrorCode, LLMRuntimeError

    qualified_runtime(agent, monkeypatch)
    context = proposal('继续找房', 'needs')
    context.update(control='resume', control_quote='继续找房')
    agent.actions.append({'task_context': context, 'reply': ''})
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT) for _ in range(3)])
    response = post(agent, ORIGINAL['A12']['raw_current_message'])
    assert response.status_code == 200, response.text
    assert response.json()['conversation_agent']['tool_calls'] == 0
    assert agent.calls
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
