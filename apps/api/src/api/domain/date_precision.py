"""Literal calendar precision, not invented early/middle/late day boundaries."""
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ApproximateMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    year_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    part: Literal["early", "middle", "late", "end"]

    def label(self):
        year, month = map(int, self.year_month.split("-"))
        return f"{year}年{month}月" + {"early":"上旬", "middle":"中旬", "late":"下旬", "end":"底"}[self.part] + "（具体日期未定）"


def approximate_move_in(quote: str, *, today: date) -> dict | None:
    parts = [(name, pattern) for name, pattern in (
        ("early", r"月初|上旬|\bearly\b"),
        ("middle", r"月中|中旬|\bmid(?:dle)?\b"),
        ("late", r"下旬|\blate\b"),
        ("end", r"月底|月末|\bend of\b")) if re.search(pattern, quote, re.IGNORECASE)]
    if len(parts) != 1:
        return None
    if re.search(r"下个月|next month", quote, re.IGNORECASE):
        year, month = today.year + (today.month == 12), today.month % 12 + 1
    else:
        if len(re.findall(r"(?:1[0-2]|[1-9])月", quote)) > 1:
            return None
        match = re.search(r"(?:(\d{4})年)?\s*(1[0-2]|[1-9])月", quote)
        if match:
            year = int(match[1]) if match[1] else today.year + (1 if "明年" in quote else 0)
            month = int(match[2])
        else:
            names = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
            matches = [i for i, name in enumerate(names, 1) if re.search(r"\b"+name+r"\b", quote, re.IGNORECASE)]
            if len(matches) != 1:
                return None
            year, month = today.year, matches[0]
            if re.search(r"\bnext\b", quote, re.IGNORECASE) and month <= today.month:
                year += 1
    return {"year_month":f"{year:04}-{month:02}", "part":parts[0][0]}


def validate_move_in_precision(value, quote, *, today):
    expected = approximate_move_in(quote, today=today)
    given = value.get("approximate")
    if expected is not None:
        if given != expected or value.get("earliest") or value.get("latest"):
            raise ValueError("DATE.PRECISION_MISMATCH: retain approximate month part without day bounds")
    elif given is not None:
        raise ValueError("DATE.APPROXIMATION_NOT_GROUNDED")
    elif re.search(r"月初|上旬|月中|中旬|下旬|月底|月末|\b(?:early|mid|middle|late|end of)\b", quote, re.IGNORECASE):
        raise ValueError("DATE.UNRESOLVED_APPROXIMATION: do not invent precise bounds")
