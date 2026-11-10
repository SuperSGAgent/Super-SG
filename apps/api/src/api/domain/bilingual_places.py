"""Source-attributed exact public building names, never coordinate authority."""
from dataclasses import dataclass

from api.domain.location_catalog import place_key


@dataclass(frozen=True)
class BilingualPlace:
    name: str
    aliases: tuple[str, ...]
    source: str


PLACES = (
    BilingualPlace("PEOPLE'S PARK COMPLEX", ("珍珠坊",),
        'https://chinatown.sg/shop/peoples-park-complex/'),
    BilingualPlace("PEOPLE'S PARK CENTRE", ("珍珠大厦", "珍珠大廈"),
        'https://chinatown.sg/shop/peoples-park-centre/'),
)


def bilingual_place(query: str) -> BilingualPlace | None:
    key = place_key(query)
    return next((place for place in PLACES
        if key in {place_key(name) for name in (place.name, *place.aliases)}), None)
