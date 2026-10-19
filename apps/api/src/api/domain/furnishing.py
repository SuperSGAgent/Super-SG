"""Bounded requirement vocabulary; never infer a listing's furnishing facts."""

import re
import unicodedata

FURNISHING_ALIASES = {
    **dict.fromkeys(
        ("家具齐全", "全套家具", "全配家具", "fully furnished", "furnished"),
        ("furnished",),
    ),
    **dict.fromkeys(
        (
            "部分家具",
            "半配家具",
            "partially furnished",
            "partially_furnished",
            "partial",
            "partially",
        ),
        ("partially_furnished",),
    ),
    **dict.fromkeys(
        ("无家具", "没有家具", "不带家具", "unfurnished"), ("unfurnished",)
    ),
    **dict.fromkeys(("有家具", "带家具"), ("furnished", "partially_furnished")),
}


def normalize_furnishing(value: str) -> tuple[str, ...] | None:
    key = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    return FURNISHING_ALIASES.get(key)


def furnishing_literal(clause: str) -> tuple[str, str | None]:
    """Classify only explicit phrases; negations/alternatives stay unresolved."""
    if not re.search(r"家具|furnish", clause, re.IGNORECASE):
        return "absent", None
    if re.search(
        r"(?:取消|不再要求|不需要)\s*家具要求|(?:remove|cancel|no longer need)\s+(?:the\s+)?furnishing\s+requirement",
        clause,
        re.IGNORECASE,
    ):
        return "remove", None
    if re.search(
        r"不要|不是|不一定|不确定|不需要|不要求|取消|或者|还是|或|\b(?:not|don't|maybe|or)\b",
        clause,
        re.IGNORECASE,
    ):
        return "clarify", None
    if re.search(r"家具\s*(?:最好|尽量|希望|必须|需要)?\s*有", clause):
        return "set", "有家具"
    found = []
    occupied: list[tuple[int, int]] = []
    for alias in sorted(FURNISHING_ALIASES, key=len, reverse=True):
        pattern = re.escape(alias).replace(r"\ ", r"\s+")
        if alias.isascii():
            pattern = r"(?<![A-Za-z_])" + pattern + r"(?![A-Za-z_])"
        for match in re.finditer(pattern, clause, re.IGNORECASE):
            if any(
                match.start() < end and match.end() > start for start, end in occupied
            ):
                continue
            occupied.append(match.span())
            found.append(match.group())
    if not found or len({normalize_furnishing(item) for item in found}) != 1:
        return "clarify", None
    return "set", found[0]
