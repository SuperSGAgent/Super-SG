"""Source-local room comparison facts. Deliberately not ranking or need evidence."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from api.domain.room_quality import room_quality


@dataclass(frozen=True)
class FacetEvidence:
    field: str
    span: tuple[int, int]
    quote: str
    observation_id: str
    scope: str = 'selected_room'


@dataclass(frozen=True)
class SourceEquipmentConditionUnit:
    """One raw, same-field/room/equipment policy, not a matching permission."""
    field: str
    span: tuple[int, int]
    quote: str
    observation_id: str
    scope: str
    room: str | None
    equipment: str = 'air_conditioning'
    material_aspects: tuple[str, ...] = ()


@dataclass(frozen=True)
class RoomComparisonFacet:
    feature: str
    status: Literal['present', 'absent', 'unknown', 'conflict']
    value: bool | Decimal | str | None = None
    evidence: tuple[FacetEvidence, ...] = ()
    limitations: tuple[str, ...] = ()
    condition_units: tuple[SourceEquipmentConditionUnit, ...] = ()
    unknown_usage_aspects: tuple[str, ...] = ()


def requested_condition_units(facet, *, offer_room=None):
    """Source facts retain THEIR room identity, never a borrowed selected fit.

    An unresolved inspected offer can still disclose an explicitly named room's
    policy as that room's source words. Its applicability stays unknown. When
    an actual offer room is bound, another room's charge cannot satisfy it.
    Shared-space/subjectless clauses do not become bedroom policy.
    """
    return tuple(unit for unit in facet.condition_units if unit.material_aspects
        and (unit.scope == 'selected_room' or offer_room is None
            and unit.scope == 'unresolved_offer' and unit.room is not None))


ROOM = r'小房(?:间)?|普通房(?:间)?|主人房|small room|common room|master room'
ROOMS = {'small': r'小房(?:间)?|small room', 'common': r'普通房(?:间)?|common room',
         'master': r'主人房|master room'}
SHARED = r'客厅|厨房|走廊|阳台|living room|kitchen|corridor|balcony'
FUTURE = r'以后|未来|将来|计划|打算|可(?:以)?(?:商量)?安装|可加装|需要.{0,8}安装|will install|can install|if .*want'
AC = r'空调|冷气|air[ -]?con(?:dition(?:ing|ed|er)?)?|a/c'
NEG_AC = rf'(?:没(?:有)?|无|未装|不带)\s*(?:安装)?(?:空调|冷气)|(?:no|without)\s+(?:room\s+)?(?:{AC})'
UNKNOWN = r'未(?:写|提|说明|注明)|没(?:有)?(?:写|提|说明)|不(?:清楚|确定)|unknown|not (?:stated|specified)'
BED_CATEGORY = re.compile(
    r'(?<![a-z])(?P<category>Queen|King)[ -]*(?:sized?[ -]*)?(?:大床|床|bed(?![a-z]))'
    r'|单人床|(?<![a-z])single[ -]+bed(?![a-z])', re.IGNORECASE)


def aircon_condition_units(row, *, offer_room=None):
    """Keep parallel restrictions attached to their explicit equipment subject.

    Delimiters do not by themselves establish a new subject. A new room,
    equipment, field, unrelated clause or full stop does. We retain whole raw
    policy ranges, including their period/trigger/rate, rather than extracting
    an isolated hour, timer or money token. Unknown scope never becomes fit.
    """
    texts = [(field, getattr(row, field, None) or '') for field in ('title', 'description')]
    alltext = '\n'.join(text for _, text in texts)
    evidence = getattr(row, 'advisor_evidence', None)
    blocked = bool(evidence and (evidence.multiple_addresses or evidence.privacy_conflict))
    kinds = {key for key, pattern in ROOMS.items() if re.search(pattern, alltext, re.IGNORECASE)}
    multiple = len(kinds) > 1 or bool(re.search(r'另有|另外(?:一间|有)|还有(?:一间|普通房|主人房)|also available', alltext, re.IGNORECASE))
    other_device = re.compile(r'风扇|風扇|冰箱|热水器|熱水器|洗衣机|洗衣機|'
        r'做饭|做飯|煮饭|煮飯|访客|訪客|租金|月租|房租|租期|门禁|門禁|'
        r'\b(?:fan|fridge|refrigerator|heater|washer|washing machine|cooking|visitors|rent|lease)\b', re.IGNORECASE)
    continuation = re.compile(r'定时|定時|超额|超額|超时|超時|额外|額外|加时|加時|冷气费|冷氣費|'
        r'\d+(?:\.\d+)?\s*(?:小时|小時|hours?\b|hrs?\b)|'
        r'\d+\s*(?:am|pm|点|點)(?:[^，,。；;\n]{0,12}\d+\s*(?:am|pm|点|點))|'
        r'\b(?:on\s+timer|timer|overtime|extra|charge|fee)\b|'
        r'\$\s*\d+(?:\.\d+)?\s*/\s*(?:hour|hr)\b', re.IGNORECASE)
    units = []
    for field, source in texts:
        active_room, current = None, None
        def close(source=source, field=field):
            nonlocal current
            if current is None:
                return
            start, end, scope, room = current
            quote = source[start:end]
            aspects = []
            if re.search(r'小时|小時|每晚|每天|晚上|夜间|夜間|\d+\s*(?:hours?|hrs?)\b|\b(?:hours?|hrs?|night|daily|nightly)\b|\d\s*(?:am|pm)\b', quote, re.IGNORECASE):
                aspects.append('usage_window')
            if re.search(r'定时|定時|\btimer\b', quote, re.IGNORECASE):
                aspects.append('timer')
            if re.search(r'超额|超額|超时|超時|额外|額外|加时|加時|冷气费|冷氣費|收费|收費|'
                    r'\b(?:extra|overtime|fee|charge)\b|\$\s*\d+(?:\.\d+)?\s*/\s*(?:hour|hr)\b', quote, re.IGNORECASE):
                aspects.append('extra_fee')
            units.append(SourceEquipmentConditionUnit(field, (start, end), quote,
                str(getattr(row, 'observation_id', '')), scope, room,
                material_aspects=tuple(aspects)))
            current = None
        # Decimal points/rates remain inside their original source token.
        separators = list(re.finditer(r'[，,。；;\n]|(?<!\d)\.(?=\s|$)', source))
        start = 0
        for separator in (*separators, None):
            stop = separator.start() if separator else len(source)
            end = separator.end() if separator else stop
            clause = source[start:stop]
            labels = [key for key, pattern in ROOMS.items() if re.search(pattern, clause, re.IGNORECASE)]
            if len(labels) == 1 and labels[0] != active_room:
                close()
                active_room = labels[0]
            shared = bool(re.search(SHARED, clause, re.IGNORECASE))
            scoped = not blocked and not shared and (not multiple or offer_room is not None and active_room == offer_room)
            scope = ('selected_room' if scoped else 'shared_space' if shared else 'unresolved_offer')
            if re.search(FUTURE + '|' + UNKNOWN, clause, re.IGNORECASE):
                scope = 'unresolved_offer'
            ac = re.search(AC, clause, re.IGNORECASE)
            device = other_device.search(clause)
            if ac:
                if current is not None and (current[2:] != (scope, active_room)
                        or device is not None and device.start() < ac.start()):
                    close()
                beginning = start
                # Do not turn a preceding unrelated travel/cooking/device
                # description into an equipment policy unit.
                if re.search(r'步行|走路|地铁|做饭|煮|\b(?:walk|MRT|bus|cooking)\b', clause[:ac.start()], re.IGNORECASE) or device and device.start() < ac.start():
                    beginning += ac.start()
                after_device = other_device.search(clause, ac.end())
                policy_end = start + after_device.start() if after_device else end
                if current is None:
                    current = (beginning, policy_end, scope, active_room)
                else:
                    current = (current[0], policy_end, scope, active_room)
                if after_device:
                    close()
            elif current is not None and not device and continuation.search(clause) and current[2:] == (scope, active_room):
                current = (current[0], end, scope, active_room)
            else:
                close()
            if separator is None or separator.group() in {'。', '.'}:
                close()
            start = end
    return tuple(units)


def room_comparison_facets(row, *, offer_room=None):
    """Return immutable positive/negative/unknown/conflicting source facts.

    Same-room party price variants do not create multiple room scopes. Explicit
    distinct room labels do. An unbound other-room claim is never inherited.
    """
    texts = [(field, getattr(row, field, None) or '') for field in ('title', 'description')]
    alltext = '\n'.join(source for _, source in texts)
    evidence = getattr(row, 'advisor_evidence', None)
    blocked = bool(evidence and (evidence.multiple_addresses or evidence.privacy_conflict))
    kinds = {key for key, pattern in ROOMS.items() if re.search(pattern, alltext, re.IGNORECASE)}
    multiple = len(kinds) > 1 or bool(re.search(r'另有|另外(?:一间|有)|还有(?:一间|普通房|主人房)|also available', alltext, re.IGNORECASE))
    records = {key: [] for key in ('air_conditioning', 'window', 'private_bathroom', 'room_area_sqm', 'bed_size', 'fan')}
    notes = {key: [] for key in records}
    for field, source in texts:
        active_room = None
        for clause_match in re.finditer(r'[^，,。；;\n]+', source):
            clause = clause_match.group()
            labels = [key for key, pattern in ROOMS.items() if re.search(pattern, clause, re.IGNORECASE)]
            if len(labels) == 1:
                active_room = labels[0]
            scoped = not blocked and (not multiple or offer_room is not None and active_room == offer_room)
            shared = bool(re.search(SHARED, clause, re.IGNORECASE))
            future = bool(re.search(FUTURE, clause, re.IGNORECASE))
            raw = FacetEvidence(field, clause_match.span(), clause, str(row.observation_id),
                'selected_room' if scoped and not shared else 'shared_space' if shared else 'unresolved_offer')
            ac = re.search(AC, clause, re.IGNORECASE)
            ac_raw = raw
            if ac:
                # Condition quotation authority cannot smuggle a neighbouring
                # advertisement travel claim into normal measured-route prose.
                travel = r'步行|走路|地铁|\bMRT\b|\bbus\b|\d+\s*(?:分钟|mins?\b|minutes?\b)'
                negative_match = re.search(NEG_AC, clause, re.IGNORECASE)
                start = (negative_match.start() if negative_match else ac.start()) if re.search(travel, clause[:ac.start()], re.IGNORECASE) else 0
                after = re.search(travel, clause[ac.end():], re.IGNORECASE)
                end = ac.end() + after.start() if after else len(clause)
                ac_raw = FacetEvidence(field, (clause_match.start()+start, clause_match.start()+end),
                    clause[start:end], str(row.observation_id), raw.scope)
            if future and not ac and (records['air_conditioning'] or notes['air_conditioning']):
                notes['air_conditioning'].append(ac_raw)
            if ac:
                negative_matches = tuple(re.finditer(NEG_AC, clause, re.IGNORECASE))
                future_match = re.search(FUTURE, clause, re.IGNORECASE)
                for mention in re.finditer(AC, clause, re.IGNORECASE):
                    future_at_mention = future_match is not None and future_match.start() < mention.start()
                    if not scoped or shared or future_at_mention or re.search(UNKNOWN, clause, re.IGNORECASE) or re.search(r'不是没有|并非没有|not without|not no', clause, re.IGNORECASE):
                        notes['air_conditioning'].append(ac_raw)
                    else:
                        negative = any(m.start() <= mention.start() and m.end() >= mention.end() for m in negative_matches)
                        records['air_conditioning'].append((not negative, ac_raw))
                if future:
                    notes['air_conditioning'].append(ac_raw)
            if re.search(r'风扇|\bfan\b', clause, re.IGNORECASE) and scoped and not shared and not future:
                records['fan'].append((True, raw))
            if not scoped or shared or future:
                continue
            for key, positive, negative in (
                ('window', r'有窗(?:户)?|带窗|窗户|with (?:a )?window|has (?:a )?window', r'无窗|没(?:有)?窗|windowless|no windows?|without (?:a )?window'),
                ('private_bathroom', r'房内附独用浴室|房内独用浴室|in.room private bathroom|en[ -]?suite|private bathroom|attached bathroom|独卫|独立卫生间|独立卫浴', r'无独卫|没有独卫|共用(?:卫生间|浴室)|shared bathroom|no private bathroom'),
            ):
                negatives = tuple(re.finditer(negative, clause, re.IGNORECASE))
                positives = tuple(re.finditer(positive, clause, re.IGNORECASE))
                if not re.search(UNKNOWN, clause, re.IGNORECASE):
                    records[key].extend((False, raw) for _ in negatives)
                    records[key].extend((True, raw) for positive_match in positives
                        if not any(negative_match.start() <= positive_match.start()
                            and negative_match.end() >= positive_match.end() for negative_match in negatives))
            area = re.search(r'(?:房间面积|room area)?\s*(\d+(?:\.\d+)?)\s*(平方米|平米|m²|sqm|平方尺|sq\.?\s*ft|square feet)', clause, re.IGNORECASE)
            if area and not re.search(r'整套|单位面积|unit area|floor area|建筑面积', clause, re.IGNORECASE):
                value = Decimal(area.group(1))
                if re.search(r'平方尺|sq|square feet', area.group(2), re.IGNORECASE):
                    value *= Decimal('0.09290304')
                if 0 < value <= 100:
                    records['room_area_sqm'].append((value, raw))
            # Compare categories, not spelling; retain every original source
            # proof. Distinct explicit categories in one clause still conflict.
            for bed in BED_CATEGORY.finditer(clause):
                category = bed.group('category')
                value = f'{category.title()} bed' if category else 'single bed'
                records['bed_size'].append((value, raw))
    # Existing safe ranking facts may enrich a comparison, never the reverse.
    for fact in room_quality(row).features:
        if not records[fact.feature] and fact.span is not None:
            records[fact.feature].append((fact.value, FacetEvidence(fact.field, fact.span, fact.quote, fact.observation_id)))
    facets = []
    for key, claims in records.items():
        values = {value for value, _ in claims}
        status = 'conflict' if len(values) > 1 else 'present' if values and next(iter(values)) is not False else 'absent' if values else 'unknown'
        condition_units = aircon_condition_units(row, offer_room=offer_room) if key == 'air_conditioning' else ()
        known_aspects = {aspect for unit in condition_units if unit.scope == 'selected_room'
            for aspect in unit.material_aspects}
        unknown = tuple(aspect for aspect in ('usage_window', 'timer', 'extra_fee')
            if aspect not in known_aspects) if key == 'air_conditioning' and status != 'absent' else ()
        if key == 'air_conditioning' and 'extra_fee' in known_aspects:
            fee_clauses = [clause for unit in condition_units if unit.scope == 'selected_room'
                and 'extra_fee' in unit.material_aspects
                for clause in re.split(r'[，,。；;\n]', unit.quote)
                if re.search(r'超额|超額|超时|超時|额外|額外|冷气费|冷氣費|收费|收費|\$|SGD|\b(?:extra|fee|charge|overtime)\b', clause, re.IGNORECASE)]
            # An operating window is not the charge's billing period. Do not
            # borrow "per night" from the hour limit for a separate "$5" fee.
            if not any(re.search(r'(?:S?\$|SGD)\s*\d|\d\s*(?:元|新币|新幣)', clause, re.IGNORECASE)
                    and re.search(r'每(?:小时|小時|天|晚|月|次)|(?:/|per\s+)(?:hour|hr|night|day|month|use)|\b(?:hourly|monthly)\b', clause, re.IGNORECASE)
                    for clause in fee_clauses):
                unknown += ('extra_fee_rate',)
        facets.append(RoomComparisonFacet(key, status, next(iter(values)) if len(values) == 1 else None,
            tuple(dict.fromkeys(raw for _, raw in claims)) + tuple(dict.fromkeys(notes[key])),
            ('source_scope_or_current_availability_unconfirmed',) if notes[key] else (), condition_units, unknown))
    return tuple(facets)


def published_room_comparison_facets(row, *, decision=None, offer_room=None):
    """One restrictive publication view over unchanged source-fact ledgers."""
    from dataclasses import replace

    from api.domain.rental_claim_projection import project_rental_claims
    facets = room_comparison_facets(row, offer_room=offer_room)
    if (not getattr(row, "listing_id", None) or decision is not None and (
            str(decision.listing_id) != str(row.listing_id)
            or str(decision.observation_id) != str(row.observation_id))):
        return tuple(replace(facet, status="unknown", value=None) for facet in facets)
    material = project_rental_claims(row, decision)
    result = []
    for facet in facets:
        status = material.feature_publication_status(facet.feature, facet.status,
            evidence=facet.evidence)
        result.append(facet if status == facet.status else replace(facet,
            status=status, value=None))
    return tuple(result)
