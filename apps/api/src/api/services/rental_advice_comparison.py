"""Purpose-scoped dialogue from an unchanged, complete source-fact ledger."""
import re
from dataclasses import dataclass
from typing import Literal

from api.commute.display import display_minutes
from api.domain.rental_decision import RentalDecision
from api.domain.rental_room_facets import (
    published_room_comparison_facets,
    requested_condition_units,
    room_comparison_facets,
)
from api.domain.room_quality import (
    published_room_quality,
    requested_comparison_features,
    room_source_claims,
)


@dataclass(frozen=True)
class ComparisonPresentationPlan:
    purpose: Literal['decision', 'owned', 'retained']
    material_features: tuple[str, ...]
    requested_features: tuple[str, ...]
    included_indices: tuple[int, ...]
    source_requested_features: tuple[str, ...] = ()


class _SourceLine(str):
    """Renderer-internal text plus exact raw quotation occurrences, not a DTO."""
    def __new__(cls, text, quotations):
        value = super().__new__(cls, text)
        value.quotations = tuple(quotations)
        return value


def _source_line(text, entry, evidence, fragments):
    from api.services.rental_source_quotation import occurrence
    row, _, source, *_ = entry
    quotations = []
    cursor, end = text.find('“') + 1, text.rfind('”')
    if cursor == 0 or end < cursor:
        return text
    for fragment in fragments:
        if not fragment:
            continue
        position = text.find(fragment, cursor, end)
        if position < 0:
            continue
        for proof in evidence:
            raw_offset = proof.quote.find(fragment)
            if raw_offset < 0:
                continue
            item = occurrence(row, source, proof.field, proof.span[0] + raw_offset,
                proof.span[0] + raw_offset + len(fragment), position)
            if item and item.text == fragment:
                quotations.append(item)
                break
        cursor = position + len(fragment)
    return _SourceLine(text, quotations)


def _paired_offer_lines(entries, labels, state, included, *, chinese):
    """Compare existing source/party/month facts, never choose or assess rooms."""
    from dataclasses import replace

    from api.domain.rental_offer_comparison import offer_comparison_view
    from api.services.rental_ad_families import likely_advertisement_family

    views = [offer_comparison_view(entry[0], entry[1], state)
        if index in included else None for index, entry in enumerate(entries)]
    lines = []
    for index in range(1, len(entries)):
        first, other = views[0], views[index]
        if (first is None or other is None or first.occupants != other.occupants
                or first.listing_id == other.listing_id
                or first.observation_id == other.observation_id
                or likely_advertisement_family(entries[0][0], entries[index][0])):
            continue
        if first.monthly_amount != other.monthly_amount:
            lines.append((f'按同为{first.occupants}人入住的广告基础月租比较，'
                f'{labels[0]}为S${first.monthly_amount:g}/月，'
                f'{labels[index]}为S${other.monthly_amount:g}/月；'
                '这不是含所有费用的最终总价。') if chinese else (
                f'For the same {first.occupants}-person advertised monthly base rent, '
                f'{labels[0]} is S${first.monthly_amount:g}/month and '
                f'{labels[index]} is S${other.monthly_amount:g}/month; '
                'these are not final all-in costs. '))
        if first.alternative_party_terms and other.single_only_terms:
            flexible, limited = 0, index
        elif other.alternative_party_terms and first.single_only_terms:
            flexible, limited = index, 0
        else:
            continue
        alternative = min(views[flexible].alternative_party_terms,
            key=lambda term: (not bool(re.search(r'[\u4e00-\u9fff]', term.quote)) if chinese
                else bool(re.search(r'[\u4e00-\u9fff]', term.quote)), len(term.quote)))
        single = min(views[limited].single_only_terms, key=lambda term: len(term.quote))
        beginning = '人数报价安排也不同：' if chinese else 'Advertised party arrangements also differ: '
        a = (f'{labels[flexible]}对同一房型另列人数报价原文“{alternative.quote}”；' if chinese else
            f'{labels[flexible]} also quotes another party size for the same room: “{alternative.quote}”; ')
        b = (f'{labels[limited]}这条广告注明“{single.quote}”。' if chinese else
            f'{labels[limited]} states “{single.quote}” in its advertisement. ')
        first_line = _source_line(a, entries[flexible], (alternative,), (alternative.quote,))
        second_line = _source_line(b, entries[limited], (single,), (single.quote,))
        end = ('这只是广告安排的差别，其他入住资格、适用细节及当前可租状态仍需确认。' if chinese else
            'This compares advertised arrangements only; eligibility, applicability and current vacancy remain unconfirmed. ')
        quotations = [replace(q, reply_start=q.reply_start + len(beginning),
            reply_end=q.reply_end + len(beginning)) for q in first_line.quotations]
        quotations += [replace(q, reply_start=q.reply_start + len(beginning) + len(first_line),
            reply_end=q.reply_end + len(beginning) + len(first_line)) for q in second_line.quotations]
        lines.append(_SourceLine(beginning + first_line + second_line + end, quotations))
    return lines


def presentation_plan(entries, ledgers, requested, *, purpose='decision', source_requested=(), source_facets_only=False):
    """Select decision evidence; do not promote or rewrite any source fact.

    Diagnostic excluded sources retain their blockers in the outer answer.
    Their unrelated comfort facts are not reasons to recommend them. An explicit
    owned-source comparison is different: its requested factual scope is kept.
    """
    included = tuple(i for i, entry in enumerate(entries) if purpose == 'owned'
        or not (getattr(entry[1], 'eligibility', None) == 'excluded'
            or any(c.outcome == 'conflict' for c in getattr(entry[1], 'conditions', ()))))
    active = []
    for feature in ('air_conditioning', 'room_area_sqm', 'bed_size', 'fan'):
        if source_facets_only and feature not in source_requested:
            continue
        indices = range(len(entries)) if feature in source_requested else included
        facets = [next(f for f in ledgers[i] if f.feature == feature) for i in indices]
        if not facets or (feature not in source_requested
                and not any(f.status != 'unknown' or f.evidence for f in facets)):
            continue
        # Shared fan/bed facts need not crowd out a material difference. Source
        # conflicts and room-area evidence remain meaningful in their own right.
        distinct = {(f.status, str(f.value)) for f in facets}
        if feature in source_requested or feature == 'air_conditioning' or feature == 'room_area_sqm' or len(distinct) > 1:
            active.append(feature)
    return ComparisonPresentationPlan(purpose, tuple(active), tuple(requested), included, tuple(source_requested))


def comparison_text(entries, *, chinese=True, state=None, labels=None,
                    purpose='decision', delivery_status=None, quotation_occurrences=None,
                    source_facet_requests=(), facet_deliveries=None, source_facets_only=False):
    source_requested = tuple(request.feature for request in source_facet_requests)
    requested = tuple(dict.fromkeys((*(requested_comparison_features(state) if not source_facets_only else ()),
        *(feature for feature in source_requested if feature in {'window', 'private_bathroom'}))))
    if not entries:
        return _coverage_text(delivery_status, chinese=chinese)
    if len(entries) < 2 and not requested and not source_requested:
        return _coverage_text(delivery_status, chinese=chinese)
    labels = labels or [f'第{i+1}项' if chinese else f'Option {i+1}' for i in range(len(entries))]
    # This utility also compares literal unbound source-only records, without
    # an AgentStep/selection identity. Keep that original raw ledger API apart
    # from the stricter publication view required for actual typed room entries.
    ledgers = [(room_comparison_facets(entry[0], offer_room=_offer_room(entry, state))
        if not getattr(entry[0], 'listing_id', None) and not isinstance(entry[1], RentalDecision) else
        published_room_comparison_facets(entry[0], decision=entry[1], offer_room=_offer_room(entry, state)))
        for entry in entries]
    features = [{f.feature: f.value for f in ledger if f.status in {'present', 'absent'}} for ledger in ledgers]
    plan = presentation_plan(entries, ledgers, requested, purpose=purpose,
        source_requested=source_requested, source_facets_only=source_facets_only)
    lines = (_paired_offer_lines(entries, labels, state, plan.included_indices, chinese=chinese)
        if not source_facets_only else [])
    names = {'window': ('窗户', 'window'), 'private_bathroom': ('独立卫生间', 'private bathroom')}
    for feature in requested:
        name, english_name = names[feature]
        for index, (label, facts) in enumerate(zip(labels, features, strict=True)):
            value = facts.get(feature)
            if value is None:
                ambiguous = _bathroom_claim(entries[index][0]) if feature == 'private_bathroom' else None
                detail = f'原文“{ambiguous.quote}”未证明房内独享' if ambiguous else '尚未核实，不等于没有'
                text = (f'{label}的{name}证据仍不足：{detail}。' if chinese else
                    f'{label}: evidence for a {english_name} is insufficient; '+
                    (f'“{ambiguous.quote}” does not establish an in-room exclusive bathroom. ' if ambiguous else
                     'unknown does not mean absent. '))
                lines.append(_source_line(text, entries[index], (ambiguous,), (ambiguous.quote,)) if ambiguous else text)
            else:
                lines.append(f'{label}广告明确写'+('有' if value else '无')+name+'。' if chinese else
                    f'{label}: the source explicitly states '+('a ' if value else 'no ')+english_name+'. ')
    material_drafts = []
    lines.extend(_material_facets(ledgers, labels, chinese=chinese, plan=plan, entries=entries,
        state=state, material_drafts=material_drafts))
    for index in range(1, len(entries)):
        for feature, positive, negative, english_positive, english_negative in (
            ('window', '有窗', '无窗', 'a window', 'no window'),
            ('private_bathroom', '有独立卫生间', '未配独立卫生间', 'a private bathroom', 'no private bathroom'),
        ):
            if source_facets_only:
                continue
            a, b = features[0].get(feature), features[index].get(feature)
            if feature in requested or a == b or 0 not in plan.included_indices or index not in plan.included_indices:
                continue
            known = [(labels[i], value) for i, value in ((0, a), (index, b)) if value is not None]
            for label, value in known:
                lines.append(f'{label}广告明确写{positive if value else negative}。' if chinese else
                    f'{label} has source evidence for {english_positive if value else english_negative}. ')
            unknown = labels[0] if a is None else labels[index] if b is None else None
            if unknown:
                name = '窗户' if feature == 'window' else '独立卫生间'
                lines.append(f'{unknown}的{name}情况仍待核实，不等于没有。' if chinese else
                    f'{unknown} has no established evidence for this feature; unknown does not mean absent. ')
        first_route, other_route = entries[0][4], entries[index][4]
        if first_route and other_route and not source_facets_only:
            a, b = first_route.observation, other_route.observation
            mode, travel_at = a.get('route', {}).get('mode'), a.get('route', {}).get('travel_at')
            destination = a.get('destination_reference', {})
            same = (bool(mode and travel_at and destination.get('label'))
                and any(destination.get(key) for key in ('address', 'postal_code', 'latitude', 'longitude', 'coordinates', 'place_id'))
                and mode == b.get('route', {}).get('mode')
                and travel_at == b.get('route', {}).get('travel_at')
                and destination == b.get('destination_reference'))
            if same and display_minutes(first_route.minutes) != display_minutes(other_route.minutes):
                shorter, longer = (labels[0], labels[index]) if first_route.minutes < other_route.minutes else (labels[index], labels[0])
                lines.append(f'在上述相同出发时刻和目的地参考点下，{shorter}的已测参考行程比{longer}短；房门接驳仍未计入。' if chinese else
                    f'For the same stated departure and destination reference, {shorter} has a shorter measured reference journey than {longer}; property access is still excluded. ')
    for index, (label, entry) in enumerate(zip(labels, entries, strict=True)):
        if source_facets_only:
            continue
        if index not in plan.included_indices:
            continue
        row = entry[0]
        claims = room_source_claims(row)
        # Bed categories are delivered once by the typed facet projection, not
        # repeated again from a second alias/wording path.
        bathroom = next((claim for claim in claims if claim.interpretation == 'bathroom_location_exclusivity_unknown'), None)
        if bathroom and published_room_quality(row, decision=entry[1]).features and any(
                f.feature == 'private_bathroom' and f.value is True for f in published_room_quality(row, decision=entry[1]).features):
            bathroom = None
        if bathroom and 'private_bathroom' not in requested:
            text = (f'{label}原文写“{bathroom.quote}”；是否房内、是否仅供你独用仍需核实，不据此认定套内独卫。' if chinese else
                f'{label} says “{bathroom.quote}”; in-room location and exclusive use are unconfirmed, so this is not proof of an en-suite. ')
            lines.append(_source_line(text, entry, (bathroom,), (bathroom.quote,)))
    if not any(features) and not lines:
        lines.append('目前没有足够可比较的房间品质依据，不能把租金更高等同于房间更大或条件更好。' if chinese else
            'Comparable room-quality evidence is insufficient; higher rent does not prove a larger or better room. ')
    prefix = ('\n两者的实际取舍：' if chinese and len(entries) == 2 else '\n这些选择的实际取舍：' if chinese else
              '\nEvidence-based tradeoffs: ')
    unique = tuple(dict.fromkeys(lines))
    positions, offset = {}, len(prefix)
    for line in unique:
        positions[str(line)] = offset
        offset += len(line)
    if facet_deliveries is not None:
        from api.services.rental_source_facet_delivery import position_facet_deliveries
        facet_deliveries.extend(position_facet_deliveries(material_drafts, positions))
    if quotation_occurrences is not None:
        from dataclasses import replace
        offset = len(prefix)
        for line in unique:
            quotation_occurrences.extend(replace(item, reply_start=item.reply_start + offset,
                reply_end=item.reply_end + offset) for item in getattr(line, 'quotations', ()))
            offset += len(line)
    return (prefix + ''.join(unique) if lines else '') + _coverage_text(delivery_status, chinese=chinese)


def _bathroom_claim(row):
    return next((claim for claim in room_source_claims(row)
        if claim.interpretation == 'bathroom_location_exclusivity_unknown'), None)


def _coverage_text(status, *, chinese):
    if status is None or status.status != 'partial':
        return ''
    scope = (f'本批{status.requested_count}条线索只完成{status.checked_count}条路线核查；'
        if status.requested_count else '仍有相关线索未完成核查；')
    if status.requested_count and status.checked_count >= status.requested_count:
        scope = f'本批{status.requested_count}条线索均已进行路线核查，但可比较房源的资格或报价证据仍不完整；'
    if status.reason == 'priority_tradeoff_unresolved':
        scope = ((f'本批{status.requested_count}条线索已完成{status.checked_count}条路线核查；'
            if status.requested_count else '已有参考行程测量；') +
            '较近线索的当前人数适用月租与取舍仍待核实；')
    reasons = {
        'tool_budget_reserved': ('本轮核查额度已用完。', 'The current checking allowance is exhausted. '),
        'time_budget_reserved_for_answer': ('剩余时间需用于交付已核实结果。', 'The remaining time is reserved for delivering the verified results. '),
        'token_budget_reserved_for_answer': ('本轮需先交付已核实结果。', 'The verified results must be delivered within the current allowance. '),
    }
    reason = reasons.get(status.execution_stop_reason, ('', ''))[0 if chinese else 1]
    if chinese:
        return '\n比较尚未完成：'+scope+reason+'先保留上述已核实事实，不能把未查的线索视为更差，也不能认定当前选择最合适。'
    scope = (f'Only {status.checked_count}/{status.requested_count} sources in this batch had route checks; '
        if status.requested_count else 'Relevant sources remain unchecked; ')
    if status.requested_count and status.checked_count >= status.requested_count:
        scope = f'All {status.requested_count} sources in this batch had route checks, but comparable eligibility or price evidence remains incomplete; '
    if status.reason == 'priority_tradeoff_unresolved':
        scope = ((f'{status.checked_count}/{status.requested_count} sources in this batch had route checks; '
            if status.requested_count else 'Reference journeys were measured; ') +
            'the applicable monthly price and tradeoff for nearer leads remain unverified; ')
    return '\nComparison remains partial: '+scope+reason+'Unchecked sources are not worse, and the current choices are not established as the best fit. '


def _offer_room(entry, state):
    """Use the same coherent source-local party/price proof, not another offer."""
    from api.domain.preferences import PreferenceField as F
    from api.domain.rental_price_evidence import compatible_monthly_price_proofs
    party = next((p.value for p in state.values if p.field == F.HOUSEHOLD_OCCUPANTS), None) if state else None
    decision = entry[1]
    amount = getattr(decision, 'comparable_monthly_total', None)
    if party is None or amount is None or getattr(decision, 'price_status', None) != 'comparable':
        return None
    proofs = compatible_monthly_price_proofs(entry[0], occupants=party, amount=amount)
    scopes = {proof.room for proof in proofs}
    return next(iter(scopes)) if len(scopes) == 1 else None


def _minimal_usage_evidence(facet, *, chinese):
    """Select complete AC conditions, not a numeric prefix of a condition.

    Keep source-local contiguous excerpts. Equivalent bilingual hour limits
    share one base occurrence, but another occurrence's additional qualifiers
    (for example a timer or extra-use charge) are not discarded as duplicates.
    The complete immutable ledger remains unchanged.
    """
    from api.domain.rental_room_facets import AC
    groups = {}
    boundary = re.compile(
        r'洗衣机|冰箱|热水器|风扇|无线网|网络|\b(?:washer|fridge|heater|fan|wifi|'
        r'Queen|King|Availability)\b|\b(?:Female|Male)\s+only|'
        r'\d+(?:\.\d+)?\s*/\s*month', re.IGNORECASE)
    usage = re.compile(
        r'\d+(?:\.\d+)?\s*(?:小时|hrs?\b|hours?\b)|'
        r'仅限|只限|晚上|夜间|夜晚|定时|额外|收费|\b(?:night|only|timer|extra|charge)\b',
        re.IGNORECASE)
    hours_pattern = re.compile(r'(\d+(?:\.\d+)?)\s*(?:小时|hrs?\b|hours?\b)', re.IGNORECASE)
    for evidence in facet.evidence:
        if evidence.scope != 'selected_room':
            continue
        quote = evidence.quote
        ac = re.search(AC, quote, re.IGNORECASE)
        if ac is None:
            continue
        end = len(quote)
        other = boundary.search(quote, ac.end())
        if other:
            end = other.start()
        excerpt = quote[ac.start():end].rstrip(' 。；;')
        if not usage.search(excerpt):
            continue
        hours = hours_pattern.search(excerpt)
        night = bool(re.search(r'晚上|夜间|夜晚|睡觉|\bnight\b', excerpt, re.IGNORECASE))
        # Hour-less windows are whole conditions, never deduplicated merely
        # because both advertisements mention air conditioning.
        key = (hours.group(1), night) if hours else ('literal', excerpt.casefold())
        preferred = bool(re.search(r'[\u4e00-\u9fff]', excerpt)) == chinese
        groups.setdefault(key, []).append((preferred, excerpt, hours.span() if hours else None))
    selected = []
    for occurrences in groups.values():
        occurrences.sort(key=lambda item: item[0], reverse=True)
        _, representative, _ = occurrences[0]
        selected.append(representative)
        for _, excerpt, hours_span in occurrences[1:]:
            if excerpt == representative:
                continue
            # Preserve every additional post-hours qualifier from a translated
            # occurrence without repeating its already-delivered quantity.
            if hours_span is not None:
                marker = re.search(AC, excerpt, re.IGNORECASE)
                prefix = excerpt[marker.end():hours_span[0]]
                residue = re.sub(r'晚上|夜间|夜晚|睡觉|开|night|time|[\s(（]*', '', prefix, flags=re.IGNORECASE)
                if residue:
                    # Unrecognized pre-quantity wording may carry a distinct
                    # charge/window/permission. Preserve it, never deduplicate
                    # on the hours number alone.
                    if excerpt not in selected:
                        selected.append(excerpt)
                    continue
            tail = excerpt[hours_span[1]:] if hours_span is not None else excerpt
            period = re.match(r'\s*(?:per\s+night|each\s+night|每晚|每天)?', tail, re.IGNORECASE)
            tail = tail[period.end():].strip(' ()（）。；;')
            if tail and tail.casefold() not in representative.casefold() and tail not in selected:
                selected.append(tail)
    return tuple(selected)


def _material_facets(ledgers, labels, *, chinese, plan, entries, state, material_drafts):
    """Purpose-selected facts; full ledgers are retained outside dialogue."""
    lines = []
    unknown = {label: [] for label in labels}
    for feature in plan.material_features:
        indices = range(len(ledgers)) if feature in plan.source_requested_features else plan.included_indices
        for index in indices:
            label, ledger = labels[index], ledgers[index]
            facet = next(f for f in ledger if f.feature == feature)
            beginning, unknown_lines = len(lines), []
            explicit = feature in plan.source_requested_features
            name = {'air_conditioning': ('空调', 'room aircon'), 'fan': ('风扇', 'fan'),
                'room_area_sqm': ('房间面积', 'room area'), 'bed_size': ('床型', 'bed size')}[feature][0 if chinese else 1]
            future = None
            if feature == 'air_conditioning' and facet.status == 'absent' and facet.limitations:
                from api.domain.rental_room_facets import FUTURE
                future = next((e.quote for e in facet.evidence
                    if e.scope == 'selected_room' and re.search(FUTURE, e.quote, re.IGNORECASE)), None)
            if facet.status == 'conflict':
                lines.append(f'{label}的{name}原文互相矛盾，需核实，不能据此确认。' if chinese else
                    f'{label}: conflicting source statements about {name}; not established. ')
                unknown_lines.append(str(lines[-1]))
            elif facet.status == 'unknown':
                if explicit:
                    lines.append(f'{label}的{name}尚未有适用于这间房的明确证据，不等于没有。' if chinese else
                        f'{label}: {name} is unverified for this room; unknown does not mean absent. ')
                    unknown_lines.append(str(lines[-1]))
                else:
                    unknown[label].append(name)
            elif feature in {'air_conditioning', 'fan'}:
                if future:
                    from api.domain.rental_room_facets import NEG_AC
                    absent = next((e.quote for e in facet.evidence
                        if e.scope == 'selected_room' and re.search(NEG_AC, e.quote, re.IGNORECASE)), 'no current aircon')
                    text = (f'{label}原文“{absent}”；另说“{future}”，不代表目前已有空调。' if chinese else
                        f'{label} says “{absent}” and “{future}”; future installation is not current aircon. ')
                    lines.append(_source_line(text, entries[index], facet.evidence, (absent, future)))
                else:
                    lines.append(f'{label}广告明确写'+('有' if facet.value else '没有')+name+'。' if chinese else
                        f'{label}: the advertisement states '+('there is ' if facet.value else 'there is no ')+name+'. ')
            elif feature == 'room_area_sqm':
                lines.append(f'{label}广告标注房间面积约{facet.value:.2f}平方米；不是单位总面积。' if chinese else
                    f'{label}: advertised room area about {facet.value:.2f} square metres, not unit area. ')
            else:
                from api.domain.rental_room_facets import BED_CATEGORY
                originals = [match.group() for proof in facet.evidence
                    for match in BED_CATEGORY.finditer(proof.quote)]
                original = next((s for s in originals if bool(re.search(r'[\u4e00-\u9fff]', s)) == chinese), None)
                quoted = f'（原文“{original}”）' if original and original != facet.value else ''
                text = (f'{label}广告床型为“{facet.value}”{quoted}，不代表房间面积。' if chinese else
                    f'{label}: advertised bed size “{facet.value}” does not establish room area. ')
                # Normalized bed category is not a verbatim source quotation.
                lines.append(_source_line(text, entries[index], facet.evidence, (original,)) if quoted and chinese else text)
            if feature == 'air_conditioning':
                units = requested_condition_units(facet, offer_room=_offer_room(entries[index], state))
                limits = tuple(unit.quote for unit in units) if explicit else _minimal_usage_evidence(facet, chinese=chinese)
                if limits:
                    unscoped = explicit and any(unit.scope != 'selected_room' for unit in units)
                    heading = (f'{label}按广告原房型记载的空调条款（房型适用性仍待核实，不互套）原话：“' if unscoped else
                        f'{label}空调使用原话：“') if chinese else (
                        f'{label} advertised room-specific AC terms (applicability remains unverified; do not transfer between rooms): “' if unscoped else
                        f'{label} advertised AC usage: “')
                    text = heading + ('；' if chinese else '; ').join(limits) + ('”。' if chinese else '”. ')
                    lines.append(_source_line(text, entries[index], units if explicit else facet.evidence, limits))
                if explicit and facet.unknown_usage_aspects:
                    names = {'usage_window': ('使用时段', 'usage window'),
                        'timer': ('定时器要求', 'timer requirement'),
                        'extra_fee': ('额外冷气费及费率', 'extra-use charge and rate'),
                        'extra_fee_rate': ('额外冷气费的金额或计费周期', 'extra-use charge amount or billing period')}
                    missing = [names[key][0 if chinese else 1] for key in facet.unknown_usage_aspects]
                    lines.append(f'{label}空调的'+'、'.join(missing)+'尚未有适用于这间房的明确来源依据，仍待核实；不等于没有限制或免费。' if chinese else
                        f'{label}: AC '+', '.join(missing)+' remain unverified for this room; this does not establish unrestricted or free use. ')
                    unknown_lines.append(str(lines[-1]))
                if explicit:
                    from api.services.rental_source_price_delivery import (
                        source_price_diagnostic_line,
                        source_price_diagnostic_units,
                    )
                    price_units = source_price_diagnostic_units(entries[index][0], entries[index][1])
                    if price_units:
                        text = source_price_diagnostic_line(label, price_units, chinese=chinese)
                        lines.append(_source_line(text, entries[index], price_units,
                            tuple(unit.quote for unit in price_units)))
                        unknown_lines.append(text)
                    from api.services.rental_source_facet_delivery import (
                        facet_delivery_draft,
                    )
                    material_drafts.append(facet_delivery_draft(entries[index], facet,
                        offer_room=_offer_room(entries[index], state),
                        region_texts=tuple(map(str, lines[beginning:])), unknown_region_texts=unknown_lines))
    for label, names in unknown.items():
        if names:
            lines.append(f'{label}的'+'、'.join(names)+'尚未有适用于这间房的明确证据，不等于没有。' if chinese else
                f'{label}: '+', '.join(names)+' is unverified for this room; unknown does not mean absent. ')
    return lines
