"""Bounded shared source-card attribution for rental-owned factual guards."""
import re


def aliases(row):
    title, address = getattr(row, 'title', '') or '', getattr(row, 'address', '') or ''
    names = {title.strip(), *(p.strip() for p in re.split(r'[,，|]', address))}
    # Ad names are source authored, not a fixed list of buildings or listings.
    heading = title + '\n' + (getattr(row, 'description', '') or '')[:140]
    names.update(re.findall(r'\b[A-Z][A-Za-z0-9]*(?:\s+[A-Z][A-Za-z0-9]*){1,3}\b', heading))
    names.update(re.findall(r'(?:大牌|Blk\.?|Block)\s*(\d{1,4}[A-Z]?)', title, re.IGNORECASE))
    chinese = re.split(r'有|出租|招租|房间|普通房|主人房', title, maxsplit=1)[0].strip()
    if len(chinese) >= 4:
        names.add(chinese)
    generic = {'singapore', 'common room', 'master room', 'small room', 'no landlord', 'no agent', 'for rent'}
    return {name for name in names if len(name) >= 3 and name.casefold() not in generic}



def claim_listing_scopes(answer, rows, claims):
    names = {row.listing_id: aliases(row) for row in rows}
    context = None
    section_indent = None
    line_start = 0
    for line in answer.reply.splitlines(keepends=True):
        ordinal = re.match(r'\s*(?:(\d+)[.、)]|([①②③④⑤⑥⑦⑧⑨⑩]))\s*', line)
        invalid_ordinal = False
        if ordinal:
            index = (int(ordinal.group(1)) - 1 if ordinal.group(1) else
                     '①②③④⑤⑥⑦⑧⑨⑩'.index(ordinal.group(2)))
            invalid_ordinal = not 0 <= index < len(answer.listing_ids)
            context = {answer.listing_ids[index]} if not invalid_ordinal else None
            section_indent = len(line) - len(line.lstrip())
        elif re.match(r'\s*[-*•▪]\s*', line):
            # Only subordinate bullets inherit a numbered source card. A new
            # sibling/top-level bullet must not borrow the previous ad's proof.
            indent = len(line) - len(line.lstrip())
            if section_indent is None or indent <= section_indent:
                context = None
                section_indent = None
        matches = []
        for row in rows:
            for name in names[row.listing_id]:
                for match in re.finditer(re.escape(name), line, re.IGNORECASE):
                    matches.append((match.start(), match.end(), row.listing_id))
        for claim in (c for c in claims if line_start <= c.start < line_start+len(line)):
            preceding = [m for m in matches if m[0] < getattr(claim, "number_start", claim.start)-line_start]
            if preceding:
                # Prefer the last explicit source name; shared building aliases
                # remain ambiguous rather than selecting whichever has a price.
                position = max(m[0] for m in preceding)
                context = {m[2] for m in preceding if m[0] == position}
            available = {row.listing_id for row in rows}
            candidates = (context & available) if context is not None else available
            yield claim, candidates, invalid_ordinal
        # An explicitly named next source section also binds the following line.
        if matches:
            position = max(m[0] for m in matches)
            context = {m[2] for m in matches if m[0] == position}
        line_start += len(line)
