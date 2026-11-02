"""Answer each accepted source question from typed material and exact quotes."""
from api.domain.rental_claim_projection import source_field_label
from api.domain.rental_source_questions import source_question_material
from api.services.rental_source_quotation import occurrence

LABELS = {'deposit': ('押金', 'Deposit'), 'cleaning_fee': ('清洁费', 'Cleaning fee'),
    'electricity': ('电费', 'Electricity'), 'water': ('水费', 'Water')}


def source_question_text(row, handle, topics, *, chinese, reply_start, decision=None):
    text, quotes, seen = '', [], set()
    def add(value):
        nonlocal text
        text += value
    def quote(field, start, end):
        # No excerpt truncation inside a condition or arithmetic on raw fees.
        key = (field, start, end)
        if key in seen:
            add('同一段原文已在上方完整引述' if chinese else 'The same complete passage is quoted above')
            return
        add('“')
        item = occurrence(row, handle, field, start, end, reply_start + len(text))
        if item is None:
            raise ValueError('ANSWER.SOURCE_QUESTION_UNBOUND_QUOTE')
        quotes.append(item)
        seen.add(key)
        add(item.text + '”')
    for material in source_question_material(row, topics, decision=decision):
        if material.topic == 'occupancy':
            add('\n房间与人数：' if chinese else '\nRoom and occupancy: ')
            if material.room_scope_resolved:
                add('已有同一房型的房间月租依据，不是床位单价；但广告房间报价不证明目前独享权或空房。' if chinese else
                    'The source supports room-monthly rather than per-bed pricing for the same room type; it does not confirm present exclusive possession or vacancy. ')
            else:
                add('整间房独用还是床位、具体房间归属仍未明确，不能仅凭房型标签确认。' if chinese else
                    'Whole-room exclusive use versus a bed and the applicable room remain unverified; a room label alone is insufficient. ')
            if material.occupancy_terms:
                add('广告已写人数规定（保留原话及适用限制）：' if chinese else 'Advertised occupancy terms, preserving the original wording and qualifications: ')
                for term in material.occupancy_terms:
                    quote(term.field, *term.span)
                add('；已写的规定不能忽略，未明确的具体入住资格仍需询问，不能据此保证实际租客可入住。\n' if chinese else '; retain these stated restrictions and confirm unstated eligibility. These do not guarantee acceptance of the intended occupants.\n')
            else:
                if material.room_scope_resolved and any(p.occupants == 2 for p in material.prices):
                    add('广告列有同一房型的双人报价，但不能据此认定实际租客获准入住或已核实人数上限。' if chinese else
                        'A two-person price is advertised for the same room type, but this does not verify acceptance of the intended occupants or a maximum occupancy. ')
                add('本轮未形成可明确归属该房间的人数上限结论；原文如另有明确人数规定须保留核对，未写明的上限及具体入住资格仍需向屋主确认，不能把报价中的人数当作上限。\n' if chinese else
                    'No verified maximum-occupancy proof is bound to this room; confirm the maximum and eligibility of the intended occupants with the owner. A price tier is not an occupancy limit.\n')
            continue
        if material.topic == 'price_basis':
            add('\n计价依据：' if chinese else '\nPrice basis: ')
            # Keep room/person/period associated in each SAME source proof.
            # Only exact occurrence identity deduplicates: equal amounts do
            # not make different clauses or conditions interchangeable.
            selected = tuple(dict.fromkeys(material.prices))
            for proof in selected:
                for span in proof.source_spans:
                    quote(span.field, span.start, span.end)
                    add('；' if chinese else '; ')
            parties = {p.occupants for p in selected}
            conflicting = any(len({p.amount for p in selected
                if p.occupants == party and p.room == room}) > 1 for party, room in
                {(p.occupants, p.room) for p in selected})
            if material.room_scope_resolved and not conflicting and 2 in parties:
                add('这是该房型按入住人数列出的房间月租，双人档为两人合计，不是每人的价格，也不是床位单价；单人档不能当作双人总价。'
                    if chinese else 'These are room-monthly prices by party size: the two-person tier is the room total, not a per-person or per-bed charge. A single-person tier is not the two-person total. ')
            elif material.room_scope_resolved and not conflicting and parties == {1}:
                add('目前仅明确单人房间月租，双人整间月租仍未明确，需要询问。' if chinese else
                    'Only a single-person room-monthly price is explicit; the two-person room total still needs confirmation. ')
            else:
                add('本轮原文未能明确绑定入住人数、房型与整间或床位计价，不能把不同报价拼成两人整间月租；需向屋主确认。' if chinese else
                    'Party size, room and whole-room versus bed basis are not unambiguously linked; do not combine different quotes into a two-person room total. Ask the owner to clarify. ')
            add('广告报价不等于屋主已接受夫妻入住，也不确认最终总价或当前空房。\n' if chinese else
                'Advertised pricing does not confirm couple eligibility, final total or current vacancy.\n')
            continue
        if material.topic == 'source_context':
            add('\n完整来源文本（含尚未归属具体费用或房间的条款）：\n' if chinese else
                '\nComplete source text, including terms not assigned to a particular fee or room:\n')
            for term in material.terms:
                label = (source_field_label(term.field) if chinese else
                    {'title': 'Title', 'description': 'Advertisement body'}.get(term.field, 'Source label'))
                add(label + '：')
                quote(term.field, *term.span)
                add('\n')
            continue
        label = LABELS[material.topic][0 if chinese else 1]
        add('\n' + label + '：')
        if material.terms:
            add('广告文本已写相关说明，完整原文见下方。' if chinese else
                'Related wording appears in the advertisement; see its complete text below. ')
            add('这里只转述广告条款；按用量或过往估计不是固定总价，具体房间适用范围与未写明金额仍需确认。\n' if chinese else
                'These are advertisement terms only: usage charges or historical estimates are not a fixed total. Room applicability and amounts not explicitly stated still need confirmation.\n')
        else:
            add('本轮读到的广告文本未明确该项金额或约定，需要向屋主询问；这不等于没有此费用或免费。\n' if chinese else
                'The read advertisement text does not explicitly state an amount or arrangement; ask the owner. This does not mean no fee or free service.\n')
    if any(topic in LABELS for topic in topics):
        add('通常待询问的项目：未写明的金额、计费及分摊方式、押金退还条件与收费适用范围；这是核对清单，不是这套房已确认的收费。本轮没有联系任何人。\n' if chinese else
            'General questions to ask: unstated amounts, billing/splitting, deposit-return conditions and applicability. This is a checklist, not confirmed charges for this room. No one was contacted.\n')
    return text, tuple(quotes)
