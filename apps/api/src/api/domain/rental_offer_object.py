"""Source-local offered object, distinct from a portal's normalized category."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict


class OfferObject(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    kind: Literal['unknown', 'commercial', 'bedspace', 'shared_room'] = 'unknown'
    field: str = 'title'
    quote: str = ''


def offered_object(title, description):
    # Titles describe the offer. Body matching requires explicit letting syntax:
    # a nearby coffee shop or an apartment's bunk bed is not a commercial/bed offer.
    patterns = (
        ('commercial', r'(?:餐饮摊位|摊位|店铺|商铺|档口|咖啡店|办公室|仓库|food stall|shop unit|office space|warehouse)[^，,。；;\n]{0,16}(?:出租|招租|转租|for rent|for lease)'),
        ('bedspace', r'(?:床位|上铺|下铺|bed\s*space|bedspace)[^，,。；;\n]{0,12}(?:出租|招租|可租|for rent|available)'),
        ('shared_room', r'(?:搭房|shared bedroom|sharing room)[^，,。；;\n]{0,12}(?:出租|招租|for rent|available)'),
    )
    for field, text in (('title', title or ''), ('description', description or '')):
        for kind, pattern in patterns:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                prefix = text[max(0, match.start()-16):match.start()]
                if re.search(r'附近|邻近|楼下|旁边|不提供|没有|不是|不出租|\b(?:near|nearby|no|not)\b', prefix, re.IGNORECASE):
                    continue
                return OfferObject(kind=kind, field=field, quote=match.group())
    return OfferObject()
