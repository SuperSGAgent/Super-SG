"""Original atomic address spans, not geocoding, field inference or authority."""
import re

from api.domain.requirement_semantics import assertion_sentence_span

ADDRESS_ASSERTION = re.compile(r'[\s，,：:]*地址(?:是|为)\s*(?P<address>'
    r'[0-9]{1,5}[A-Za-z]?\s+[A-Za-z][A-Za-z0-9 .\'-]{2,140}?[，,\s]*'
    r'(?:邮编|postal(?:\s+code)?|Singapore)\s*[0-9]{6})(?![0-9])', re.IGNORECASE)


def current_address_assertion_scope(message, start, end):
    """Shared original campus/address proof, including postposed attribution."""
    from api.domain.rental_user_choices import owned_assertion_scope
    from api.domain.renter_actor import _uncertain_current_assertion

    tail = message[end:]
    if re.match(r'[\s，,。；;]*'
            r'(?:以上|上述|这|那)(?:个|些)?(?:地址|校区|情况)?(?:只|仅|并)?'
            r'(?:(?:是|来自|属于)(?:我(?:的)?)?(?:朋友|同事|亲戚|他|她)(?:的)?(?:地址|校区|情况)'
            r'|(?:不是|并非|不属于)(?:我|我们|本人|当前|现在)'
            r'|(?:是|属于)(?:我(?:的)?)?(?:旧地址|旧校区))', tail):
        return False
    low, high = assertion_sentence_span(message, start, end)
    return (owned_assertion_scope(message, start, end)
        and not _uncertain_current_assertion(message[low:high]))


def complete_literal_destination_evidence(message, value, anchor_span):
    """Retain a model-selected atomic address crossing its starting clause.

    No value is extracted or changed. The exact selected clause must begin the
    explicit address assertion and contain this exact value's start. Only its
    contiguous postal continuation may complete the quote, never another
    sentence, preceding clause, alternate address or foreign/uncertain report.
    """
    low, high = anchor_span
    if (not isinstance(value, str) or not 0 <= low < high <= len(message)
            or len(re.findall(r'(?<![0-9])[0-9]{6}(?![0-9])', message)) != 1):
        return None
    found = []
    for match in ADDRESS_ASSERTION.finditer(message):
        lead = re.match(r'[\s，,：:]*', match.group()).end()
        carrier_start, _ = assertion_sentence_span(message, low, match.end())
        if (match.start() + lead != low or match['address'] != value
                or not low <= match.start('address') < high < match.end()
                or match.end() - low > 500
                or not current_address_assertion_scope(message, carrier_start, match.end())):
            continue
        found.append(message[low:match.end()])
    return found[0] if len(found) == 1 else None
