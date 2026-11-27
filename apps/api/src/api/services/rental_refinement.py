"""Information-bearing preference questions over current, read advertisements."""
import json
from hashlib import sha256

from api.domain.conversation_language import chinese_response
from api.domain.normalization import FieldStatus
from api.domain.preferences import PreferenceField as F
from api.domain.rental_decision import assessment_input, source_snapshot
from api.domain.rental_progressive import MaterialQuestion

# Source dimension, existing preference target, and exact non-sensitive choice.
DIMENSIONS = (
    ('cooking_allowed', F.COOKING_REQUIRED, '做饭', '需要正常做饭、只需小煮，还是做饭不限',
     'cooking', 'Do you need normal cooking, only light cooking, or have no cooking requirement?'),
    ('landlord_resident', F.LANDLORD_RESIDENT_ACCEPTED, '屋主同住', '可以接受屋主同住，还是不能接受',
     'living with the owner', 'Would you accept living with the owner, or not?'),
    ('private_bathroom', F.PRIVATE_BATHROOM_REQUIRED, '独立卫生间', '更倾向独立卫生间，还是共用也可以；如果独卫是必须的，请说明',
     'a private bathroom', 'Would you prefer a private bathroom, or is sharing fine? Please say if a private bathroom is essential.'),
    ('utilities_included', F.UTILITIES_INCLUDED_REQUIRED, '水电包含', '更倾向包水电，还是可以另付并比较总费用',
     'included utilities', 'Must utilities be included, or can they be charged separately and checked in the total cost?'),
)


def refinement_question(tools, rows, decisions):
    """No source fact, preference write, route or execution authority is inferred."""
    from api.services.rental_ad_families import likely_advertisement_family
    from api.services.rental_advice_delivery import _family_card_handle
    known = {v.field for v in tools.state.values}
    known.update(a.field for a in tools.state.consultation.acknowledgements
                 if a.status in {'flexible', 'declined'})
    history = set(getattr(tools, 'progressive_question_history', ()))
    by_id = {d.listing_id: d for d in decisions}
    distinct = []
    for row in rows:
        decision = by_id[str(row.listing_id)]
        if (decision.eligibility != 'eligible' or row.listing_id not in tools.observed_listing_ids
                or not getattr(row, 'is_active', False) or not getattr(row, 'is_latest_observation', False)
                or not _family_card_handle(row, tools)
                or any(likely_advertisement_family(row, other) for other in distinct)):
            continue
        distinct.append(row)
    if len(distinct) < 2:
        return None
    snapshots = [(row, source_snapshot(assessment_input(row))) for row in distinct]
    choices = []
    for index, (attribute, field, label, prompt, english, en_prompt) in enumerate(DIMENSIONS):
        if field in known:
            continue
        signature = sha256(json.dumps(['candidate-refinement-v1', field.value]).encode()).hexdigest()
        if signature in history:
            continue
        groups = {True: [], False: []}
        for row, snapshot in snapshots:
            evidence = snapshot.evidence[attribute]
            if evidence.field_status == FieldStatus.PRESENT and type(evidence.normalized_value) is bool:
                # Independent canonical conditions override a normalized hint.
                if any(c.field == attribute and c.outcome == 'needs_source'
                       for c in by_id[str(row.listing_id)].conditions):
                    continue
                groups[evidence.normalized_value].append((row, evidence))
        yes, no = groups[True], groups[False]
        n = len(yes) + len(no)
        unknown = len(distinct) - n
        # Only an evidenced disagreement can change a choice now. Missing
        # source facts are verification work, not votes for another preference
        # question. Hard restriction questions remain in progressive_plan.
        information = len(yes) * len(no)
        if not information:
            continue
        text = (f'已读房源中，{len(yes)}套明确有“{label}”，{len(no)}套明确没有。'
            + (f'另有{unknown}套这项还不清楚。' if unknown else '')
            + f'你{prompt}？也可以说这项不限，我会继续比较。'
            if chinese_response(tools) else
            f'Among the read listings, {len(yes)} explicitly have {english} and {len(no)} do not. '
            + (f'This remains unknown for {unknown} other listings. ' if unknown else '')
            + f'{en_prompt} You can also leave this flexible; I will continue the comparison.')
        question = MaterialQuestion(topic='refinement:' + field.value, text=text,
            signature=signature, candidate_ids=tuple(str(row.listing_id) for row, _ in yes + no),
            source_references=tuple(e.normalization_provenance_reference for _, e in yes + no),
            target_fields=(field,))
        choices.append((information, n, -index, question))
    return max(choices, key=lambda item: item[:3])[3] if choices else None



def proximity_question(tools, rows, decisions):
    """Resolve the user's meaning of nearby before unrelated tenant filters."""
    from api.domain.advisor_ranking import prioritize_proximity, proximity_tier
    from api.services.rental_ad_families import likely_advertisement_family
    from api.services.rental_advice_delivery import _family_card_handle
    if not prioritize_proximity(tools.state):
        return None
    known = {v.field for v in tools.state.values}
    known.update(a.field for a in tools.state.consultation.acknowledgements
                 if a.status in {'flexible', 'declined'})
    by_id = {d.listing_id: d for d in decisions}
    candidates = []
    references = []
    for row in rows:
        if (by_id[str(row.listing_id)].eligibility == 'excluded' or proximity_tier(row) >= 2
                or row.listing_id not in tools.observed_listing_ids
                or not getattr(row, 'is_active', False) or not getattr(row, 'is_latest_observation', False)
                or any(likely_advertisement_family(row, other) for other in candidates)):
            continue
        handle = _family_card_handle(row, tools)
        if handle:
            candidates.append(row)
            references.append(handle)
    if len(candidates) < 2:
        return None
    for field in (F.COMMUTE_MODE, F.COMMUTE_MAX_MINUTES):
        signature = sha256(json.dumps(['proximity-refinement-v1', field.value]).encode()).hexdigest()
        if field in known or signature in getattr(tools, 'progressive_question_history', ()):
            continue
        chinese = chinese_response(tools)
        prefix = (f'已读到{len(candidates)}条有目的地周边区域线索的房源，但区域线索不等于实际通勤合适。'
            if chinese else f'{len(candidates)} read advertisements have destination-area leads, but these do not establish a suitable commute. ')
        question = (('你希望步行到达，还是可以接受公交或地铁通勤？也可以说交通方式不限。'
            if chinese else 'Would you like to walk, or accept bus or MRT travel? You may also leave the travel mode flexible.')
            if field == F.COMMUTE_MODE else
            ('按你接受的交通方式，单程最多愿意花多少分钟？如果没有硬性上限，也可以说时间不限。'
            if chinese else 'For your accepted travel mode, how many minutes would you allow each way? You may also say there is no time limit.'))
        suffix = ('我会按你的答案继续筛选，再核实路线；目前不会把这些广告当作已匹配推荐。'
            if chinese else 'I will use your answer to refine the search and verify routes; these advertisements are not confirmed matches.')
        return MaterialQuestion(topic='refinement:' + field.value, text=prefix + question + suffix,
            signature=signature, candidate_ids=tuple(str(r.listing_id) for r in candidates),
            source_references=tuple(dict.fromkeys(references)), target_fields=(field,))
    return None

def refinement_requirement(plan):
    from api.domain.rental_readiness import RentalInputRequirement
    question = plan.question if plan is not None and plan.action == 'ask_user' else None
    if question is None:
        return None
    # The same committed question/checkpoint proof also owns ordinary source
    # restrictions. Answering those must continue the accepted search goal.
    restriction_fields = {
        'cooking': F.COOKING_REQUIRED, 'landlord_resident': F.LANDLORD_RESIDENT_ACCEPTED,
        'pets': F.HOUSEHOLD_PETS, 'occupants': F.HOUSEHOLD_OCCUPANTS,
        'visitors': F.POLICY_VISITORS,
    }
    field = restriction_fields.get(question.topic)
    if field is not None and question.candidate_ids and question.source_references:
        return RentalInputRequirement(kind='refinement', target_fields=(field,), answer_mode='singleton')
    if not question.topic.startswith('refinement:') or not question.target_fields:
        return None
    allowed = {field for _, field, *_ in DIMENSIONS} | {F.COMMUTE_MODE, F.COMMUTE_MAX_MINUTES}
    if len(question.target_fields) != 1 or question.target_fields[0] not in allowed:
        return None
    if question.topic != 'refinement:' + question.target_fields[0].value:
        return None
    return RentalInputRequirement(kind='refinement', target_fields=question.target_fields,
        answer_mode='singleton')
