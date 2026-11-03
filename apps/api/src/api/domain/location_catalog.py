"""Shared place identifiers, not a user-intent keyword router or coordinate map.

Only exact registered area aliases authorize a provisional station reference.
Longer building/postal strings never become an area default by substring matching.
All coordinates must still come from the provider, never this catalog.
"""

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType


def place_key(text: str) -> str:
    return " ".join(
        re.sub(r"[^\w]+", " ", unicodedata.normalize("NFKC", text).casefold()).split()
    )


@dataclass(frozen=True)
class AreaDefinition:
    key: str
    aliases: tuple[str, ...]
    search_terms: tuple[str, ...]
    station_name: str | None = None
    search_aliases: tuple[str, ...] = ()


AREA_CATALOG = (
    # Residential town only. Never synthesize an MRT from its name.
    # HDB: /about-us/our-towns-and-estates/tengah; bilingual Parc Flora document.
    AreaDefinition("tengah", ("tengah", "登加"), ("tengah", "登加")),
    AreaDefinition(
        "farrer_park", ("farrer park", "花拉公园", "花拉公園"),
        ("farrer park", "花拉公园", "花拉公園"), "FARRER PARK",
    ),
    AreaDefinition(
        "toa_payoh", ("toa payoh", "大巴窑"), ("Toa Payoh", "大巴窑"), "TOA PAYOH"
    ),
    AreaDefinition(
        "ang_mo_kio", ("ang mo kio", "宏茂桥"), ("ang mo kio", "宏茂桥"), "ANG MO KIO"
    ),
    AreaDefinition(
        "paya_lebar",
        ("paya lebar", "巴耶利峇"),
        ("paya lebar", "巴耶利峇", "eunos", "geylang"),
        "PAYA LEBAR",
    ),
    AreaDefinition(
        "lavender",
        ("lavender", "劳明达"),
        ("Lavender", "Penhas"),
        "LAVENDER",
        ("18 penhas", "penhas"),
    ),
    AreaDefinition(
        "clementi", ("clementi", "金文泰"), ("clementi", "金文泰"), "CLEMENTI"
    ),
    AreaDefinition(
        "buona_vista",
        ("buona vista", "波那维斯达"),
        ("buona vista", "波那维斯达"),
        "BUONA VISTA",
    ),
    AreaDefinition("west_coast", ("west coast", "西海岸"), ("west coast", "西海岸")),
    AreaDefinition(
        "orchard",
        ("orchard", "乌节"),
        ("orchard", "乌节", "tanglin", "river valley"),
        "ORCHARD",
    ),
    AreaDefinition(
        "nus_zone",
        ("nus", "national university of singapore", "新加坡国立大学"),
        ("clementi", "金文泰", "buona vista", "west coast", "西海岸",
         "queenstown", "女皇镇", "commonwealth", "联邦", "dover", "杜佛",
         "pasir panjang", "巴西班让", "haw par villa", "虎豹别墅", "one-north", "kent ridge"),
    ),
    AreaDefinition(
        "cbd",
        ("cbd", "central business district", "中央商务区"),
        ("raffles place", "tanjong pagar", "boat quay", "marina"),
        "RAFFLES PLACE",
    ),
    AreaDefinition(
        "jurong_east",
        ("jurong east", "裕廊东", "裕廊東"),
        ("jurong east", "裕廊东", "裕廊東", "chinese garden", "裕华园", "yuhua"),
        "JURONG EAST",
    ),
    AreaDefinition(
        "international_business_park",
        ("international business park", "国际商业园"),
        (
            "international business park",
            "jurong east",
            "裕廊东",
            "chinese garden",
            "裕华园",
        ),
        "JURONG EAST",
    ),
    AreaDefinition(
        "chinatown",
        ("chinatown", "牛车水", "牛車水"),
        (
            "chinatown",
            "牛车水",
            "牛車水",
            "outram park",
            "欧南园",
            "tanjong pagar",
            "丹戎巴葛",
        ),
        "CHINATOWN",
    ),
    AreaDefinition(
        "jurong_west",
        ("jurong west", "裕廊西"),
        ("jurong west", "裕廊西", "boon lay", "文礼", "lakeside", "湖畔"),
        "BOON LAY",
    ),
    AreaDefinition(
        "tampines", ("tampines", "淡滨尼"), ("tampines", "淡滨尼"), "TAMPINES"
    ),
    AreaDefinition(
        "woodlands", ("woodlands", "兀兰"), ("woodlands", "兀兰"), "WOODLANDS"
    ),
    AreaDefinition(
        "admiralty", ("admiralty", "海军部"), ("admiralty", "海军部"), "ADMIRALTY"
    ),
    AreaDefinition(
        "sembawang", ("sembawang", "三巴旺"), ("sembawang", "三巴旺"), "SEMBAWANG"
    ),
    AreaDefinition("hougang", ("hougang", "后港"), ("hougang", "后港"), "HOUGANG"),
    AreaDefinition(
        "queenstown", ("queenstown", "女皇镇"), ("queenstown", "女皇镇"), "QUEENSTOWN"
    ),
    AreaDefinition(
        "tiong_bahru",
        ("tiong bahru", "中峇鲁"),
        ("tiong bahru", "中峇鲁"),
        "TIONG BAHRU",
    ),
    AreaDefinition("bugis", ("bugis", "武吉士"), ("bugis", "武吉士"), "BUGIS"),
    AreaDefinition("bedok", ("bedok", "勿洛"), ("bedok", "勿洛"), "BEDOK"),
    AreaDefinition(
        "pasir_ris", ("pasir ris", "巴西立"), ("pasir ris", "巴西立"), "PASIR RIS"
    ),
    AreaDefinition("simei", ("simei", "四美"), ("simei", "四美"), "SIMEI"),
    AreaDefinition(
        "bukit_batok",
        ("bukit batok", "武吉巴督"),
        ("bukit batok", "武吉巴督"),
        "BUKIT BATOK",
    ),
    AreaDefinition(
        "bukit_gombak",
        ("bukit gombak", "武吉甘柏"),
        ("bukit gombak", "武吉甘柏"),
        "BUKIT GOMBAK",
    ),
    AreaDefinition(
        "little_india",
        ("little india", "小印度"),
        ("little india", "小印度"),
        "LITTLE INDIA",
    ),
    AreaDefinition(
        "serangoon", ("serangoon", "实龙岗"), ("serangoon", "实龙岗"), "SERANGOON"
    ),
    AreaDefinition("bishan", ("bishan", "碧山"), ("bishan", "碧山"), "BISHAN"),
    AreaDefinition(
        "one_north",
        ("one-north", "one north", "纬壹", "纬壹科技城"),
        ("one-north", "one north", "纬壹", "buona vista", "波那维斯达"),
        "ONE-NORTH",
    ),
    AreaDefinition(
        "boon_lay",
        ("boon lay", "文礼"),
        ("boon lay", "文礼", "jurong west", "裕廊西"),
        "BOON LAY",
    ),
    AreaDefinition("lakeside", ("lakeside", "湖畔"), ("lakeside", "湖畔"), "LAKESIDE"),
    AreaDefinition(
        "chinese_garden",
        ("chinese garden", "裕华园"),
        ("chinese garden", "裕华园", "jurong east", "裕廊东"),
        "CHINESE GARDEN",
    ),
    AreaDefinition(
        "raffles_place",
        ("raffles place", "莱佛士坊"),
        ("raffles place", "莱佛士坊"),
        "RAFFLES PLACE",
    ),
    AreaDefinition(
        "tanjong_pagar",
        ("tanjong pagar", "丹戎巴葛"),
        ("tanjong pagar", "丹戎巴葛", "chinatown", "牛车水"),
        "TANJONG PAGAR",
    ),
    AreaDefinition(
        "outram_park",
        ("outram park", "欧南园"),
        ("outram park", "欧南园", "chinatown", "牛车水"),
        "OUTRAM PARK",
    ),
)


# Names only: coordinates and operational route availability always come from
# the provider. Dataset provenance/age are retained alongside the snapshot.
def _rail_name_definitions():
    snapshot = json.loads((Path(__file__).parent / "data" / "rail_names.json").read_text())
    grouped = {}
    for station in snapshot["stations"]:
        name = station["name"].upper()
        aliases = grouped.setdefault(name, [])
        for alias in (station["name"], station["chinese"], station["code"]):
            if alias and alias not in aliases:
                aliases.append(alias)
    existing = {a.station_name: a for a in AREA_CATALOG if a.station_name}
    merged = tuple(
        AreaDefinition(a.key, tuple(dict.fromkeys((*a.aliases, *grouped.get(a.station_name, ())))),
                       a.search_terms, a.station_name, a.search_aliases)
        for a in AREA_CATALOG
    )
    return merged + tuple(AreaDefinition(place_key(name).replace(" ", "_"), tuple(aliases),
                                        tuple(aliases[:2]), name)
                         for name, aliases in grouped.items() if name not in existing)


AREA_CATALOG = _rail_name_definitions()


def _catalog_indexes():
    areas: dict[str, AreaDefinition] = {}
    stations: dict[str, AreaDefinition] = {}
    for area in AREA_CATALOG:
        for alias in area.aliases:
            areas.setdefault(place_key(alias), area)
        if area.station_name:
            for alias in (*area.aliases, area.station_name):
                for suffix in (" MRT", " MRT STATION", "地铁站", "地铁", "地鐵站", "地鐵", "站"):
                    stations.setdefault(place_key(alias + suffix).replace(" ", ""), area)
    return MappingProxyType(areas), MappingProxyType(stations)


_AREA_INDEX, _STATION_INDEX = _catalog_indexes()


def registered_area(text: str) -> AreaDefinition | None:
    return _AREA_INDEX.get(place_key(text))


@dataclass(frozen=True)
class StationReference:
    area: AreaDefinition
    assumed: bool

    @property
    def query(self) -> str:
        return f"{self.area.station_name} MRT STATION"

    def disclosure(self) -> str:
        return (
            f"默认以{self.area.station_name.title()} MRT作为区域参考点，不代表具体公司或住宅门口；明确地址优先。"
            if self.assumed
            else f"参考终点是用户指定的{self.area.station_name.title()} MRT站。"
        )


def station_reference(text: str) -> StationReference | None:
    key = place_key(text)
    area = _AREA_INDEX.get(key)
    if area and area.station_name:
        return StationReference(area, True)
    area = _STATION_INDEX.get(key.replace(" ", ""))
    if area is not None:
        return StationReference(area, False)
    # Explicit station names outside the historical snapshot may still be
    # resolved by the provider. No arbitrary area/address becomes a default.
    explicit = re.fullmatch(r"([A-Za-z][A-Za-z -]{1,48})\s+MRT(?:\s+STATION)?", text.strip(), re.IGNORECASE)
    if explicit:
        name = explicit.group(1).strip().upper()
        area = AreaDefinition(place_key(name).replace(" ", "_"), (name,), (name,), name)
        return StationReference(area, False)
    return None


def residential_alternatives(text: str) -> tuple[str, ...]:
    """Split only explicit lists of registered areas, never a compound address.

    The literal accepted value stays intact in preference history. SQL receives
    OR alternatives rather than an impossible concatenated area name.
    """
    parts = tuple(p.strip() for p in re.split(
        r"[、,，/]|\s+(?:or|and)\s+|或者|或|和|及", text, flags=re.IGNORECASE))
    # A qualifier belongs to an AREA scope, not to an address recognizer or
    # station proof. Remove it only when the entire remainder is registered.
    # Empty/unknown list members make the original expression indivisible.
    resolved = []
    for part in parts:
        candidate = re.sub(r"\s*(?:附近|一带|周边|周围|\bnearby)\s*$", "", part,
            flags=re.IGNORECASE).strip()
        if not candidate or registered_area(candidate) is None:
            return (text,)
        resolved.append(candidate)
    if resolved:
        return tuple(dict.fromkeys(resolved))
    return (text,)
