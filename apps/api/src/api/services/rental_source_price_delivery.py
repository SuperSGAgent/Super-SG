"""Source-only price context anchored in existing monthly-price proofs.

No new amount/party classifier or admission: an incompatible source quote stays
an advertisement fact. Preserve its same-field sentence, including an adjacent
inquiry qualifier, rather than presenting only its compatible-looking number.
The existing quotation and source-facet manifest own occurrence/completeness.
"""
import re
from dataclasses import dataclass

from api.domain.rental_price_evidence import monthly_claims, source_monthly_price_proofs


@dataclass(frozen=True)
class SourcePriceDiagnosticUnit:
    field: str
    span: tuple[int, int]
    quote: str


PRICE_APPLICABILITY_UNKNOWN = (
    '这不是当前人数适用的完整月租，人数、房型及最终报价仍待核实，不能据此认定符合预算。',
    'This is not a complete monthly rent applicable to your party; party, room and final price remain unverified and do not establish budget fit. ',
)


def source_price_diagnostic_units(row, decision):
    """Expand only existing exact proof spans to their original source sentence.

    All parties/rooms inside that sentence remain verbatim source context, never
    inferred current-party variants. Field boundaries and sentence stops cannot
    authorize another sentence, another room's price or an advertisement command.
    """
    if not getattr(decision, 'price_issues', ()):
        return ()
    units = []
    for proof in source_monthly_price_proofs(row):
        for span in proof.source_spans:
            raw = getattr(row, span.field, '') or ''
            if not 0 <= span.start < span.end <= len(raw) or raw[span.start:span.end] != span.quote:
                continue
            # Reuse the price parser's existing monthly-claim occurrences;
            # its broad proof span can contain unrelated following sentences.
            # Narrow only the display anchor, never proof amount/party/period.
            anchors = tuple((span.start + claim.start, span.start + claim.end)
                for claim in monthly_claims(span.quote) if claim.amount == proof.amount)
            if not anchors:
                # Document-month context has no standalone explicit-month
                # occurrence: preserve its original proof pieces unchanged.
                units.append(SourcePriceDiagnosticUnit(span.field, (span.start, span.end), span.quote))
            for start, stop in anchors:
                left = max((match.end() for match in re.finditer(r'[。；;\n]|\.(?=\s|$)', raw[:start])), default=0)
                end = next((match.end() for match in re.finditer(r'[。；;\n]|\.(?=\s|$)', raw)
                    if match.start() >= stop), len(raw))
                units.append(SourcePriceDiagnosticUnit(span.field, (left, end), raw[left:end]))
    return tuple(dict.fromkeys(units))


def source_price_diagnostic_line(label, units, *, chinese=True):
    if not units:
        return ''
    quotations = ('；' if chinese else '; ').join('“' + unit.quote + '”' for unit in units)
    return ((f'{label}已读报价及人数原文：' if chinese else f'{label} read source price/party quotation: ')
        + quotations + ('。' if chinese else '. ') + PRICE_APPLICABILITY_UNKNOWN[0 if chinese else 1])
