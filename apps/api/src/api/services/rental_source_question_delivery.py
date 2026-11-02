"""Answer each accepted source question from typed material and exact quotes."""
from api.domain.rental_claim_projection import source_field_label
from api.domain.rental_source_questions import source_question_material
from api.services.rental_source_quotation import occurrence

LABELS = {'deposit': ('押金', 'Deposit'), 'cleaning_fee': ('清洁费', 'Cleaning fee'),
    'electricity': ('电费', 'Electricity'), 'water': ('水费', 'Water')}


def source_question_text(row, handle, topics, *, chinese, reply_start):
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
    for material in source_question_material(row, topics):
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
                add('本轮原文未能明确绑定入住人数、房型与整间或床位计价，不能把不同报价拼成双人整间月租；需向屋主确认。' if chinese else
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
    if any(topic not in {'price_basis', 'source_context'} for topic in topics):
        add('通常待询问的项目：未写明的金额、计费及分摊方式、押金退还条件与收费适用范围；这是核对清单，不是这套房已确认的收费。本轮没有联系任何人。\n' if chinese else
            'General questions to ask: unstated amounts, billing/splitting, deposit-return conditions and applicability. This is a checklist, not confirmed charges for this room. No one was contacted.\n')
    return text, tuple(quotes)
