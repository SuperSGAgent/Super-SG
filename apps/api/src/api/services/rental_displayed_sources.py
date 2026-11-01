"""Internal final-delivery provenance, never eligibility or retrieved-pool authority."""
import hashlib
from uuid import UUID

from api.domain.rental_selection import selection_limit

EVENT = 'agent.delivered_sources'


def delivery_proof(projection, tools, *, owner_id, task_id, run_id, message_id, sequence, epoch):
    sources = []
    for occurrence in projection.displayed_source_occurrences:
        source = tools.sources.get(occurrence['source'], {})
        if source.get('tool_run_id'):
            sources.append({**occurrence, 'tool_run_id': source['tool_run_id']})
    return {'version': 1, 'owner_id': owner_id, 'task_id': str(task_id), 'run_id': str(run_id),
        'client_message_id': message_id, 'turn_sequence': sequence, 'epoch': epoch,
        'final_reply_sha256': hashlib.sha256(projection.answer.reply.encode()).hexdigest(),
        'selected_ids': [str(key) for key in projection.answer.listing_ids], 'sources': sources}



def persisted_response_object(payload):
    """Validate only the persisted response envelopes consumed by this proof.

    JSONB does not enforce the writer's Python object annotation. A malformed
    historical envelope is not evidence and must not be coerced into authority.
    """
    if not isinstance(payload, dict):
        return None
    for field in ('conversation_agent', 'advisor'):
        if field in payload and not isinstance(payload[field], dict):
            return None
    agent = payload.get('conversation_agent') or {}
    epoch = agent.get('context_epoch_start_turn', 0)
    if type(epoch) is not int or epoch < 0:
        return None
    return payload

def proven_displayed_rows(proof, *, turn, run, tool_runs, owner_id, task_id, epoch):
    """Recheck exact persisted delivery and original read observation; fail closed.

    The original ad may be stale now. This grants only a new bounded read, not
    cached facts, renter qualification or any previous travel measurement.
    """
    if not isinstance(proof, dict) or run is None:
        return []
    payload = persisted_response_object(turn.response_payload)
    run_payload = persisted_response_object(run.response_payload)
    reply = turn.assistant_reply
    if payload is None or run_payload is None or not isinstance(reply, str):
        return []
    agent = payload.get('conversation_agent') or {}
    run_agent = run_payload.get('conversation_agent') or {}
    if (proof.get('version') != 1 or proof.get('owner_id') != owner_id
            or proof.get('task_id') != str(task_id) or str(turn.task_id) != str(task_id)
            or str(run.task_id) != str(task_id) or str(run.id) != str(turn.workflow_run_id)
            or proof.get('run_id') != str(run.id) or run.status != 'completed'
            or proof.get('client_message_id') != turn.client_message_id
            or run.client_message_id != turn.client_message_id
            or proof.get('turn_sequence') != turn.sequence or turn.sequence < epoch
            or proof.get('epoch') != agent.get('context_epoch_start_turn', 0)
            or proof.get('epoch') != epoch or agent.get('final_answer_valid') is not True
            or run_agent.get('final_answer_valid') is not True
            or payload.get('reply') != reply or run_payload.get('reply') != reply
            or proof.get('final_reply_sha256') != hashlib.sha256(reply.encode()).hexdigest()):
        return []
    sources = proof.get('sources')
    selected = proof.get('selected_ids')
    if (not isinstance(sources, list) or not isinstance(selected, list)
            or not all(isinstance(key, str) for key in selected)
            or selected != (payload.get('advisor') or {}).get('candidate_ids', [])
            or len(sources) + len(selected) > selection_limit(turn.user_message)):
        return []
    reads = {str(tool.id): tool for tool in tool_runs
        if str(tool.run_id) == str(run.id) and str(tool.task_id) == str(task_id)
        and tool.status == 'succeeded' and tool.tool_name in {'listings.search', 'listings.detail'}}
    result, seen = [], set(selected)
    for occurrence in sources:
        if not isinstance(occurrence, dict):
            return []
        key, observation = occurrence.get('listing_id'), occurrence.get('observation_id')
        try:
            UUID(key); UUID(observation)
        except (ValueError, TypeError, AttributeError):
            return []
        start, end, text = (occurrence.get(field) for field in ('start', 'end', 'text'))
        if (type(start) is not int or type(end) is not int or not isinstance(text, str) or not text
                or not 0 < start < end < len(reply) or reply[start:end] != text
                or reply[start - 1] != '\n' or reply[end] != '：' or key in seen):
            return []
        tool_id = occurrence.get('tool_run_id')
        if not isinstance(tool_id, str):
            return []
        tool = reads.get(tool_id)
        if tool is None:
            return []
        data = tool.result or {}
        if not isinstance(data, dict) or data.get('status') != 'succeeded':
            return []
        collections = [data.get(field, []) for field in ('listings', 'exploration_candidates')]
        if any(not isinstance(rows, list) for rows in collections):
            return []
        rows = [row for collection in collections for row in collection]
        if isinstance(data.get('listing'), dict):
            rows.append(data['listing'])
        matched = [row for row in rows if isinstance(row, dict) and row.get('listing_id') == key
            and row.get('observation_id') == observation
            and (row.get('address') or row.get('source_name')) == text]
        if not matched:
            return []
        seen.add(key)
        result.append({**matched[0], 'displayed_name': text})
    return result
