"""Catalog compilation preserves ambiguity ordering and exact endpoint scope."""

from api.domain import location_catalog as catalog


def test_alias_collisions_keep_first_catalog_definition():
    expected = {}
    for area in catalog.AREA_CATALOG:
        for alias in area.aliases:
            expected.setdefault(catalog.place_key(alias), area)
    for alias, area in expected.items():
        assert catalog.registered_area(alias) == area


def test_all_explicit_station_spellings_preserve_original_precedence():
    expected = {}
    for area in catalog.AREA_CATALOG:
        if not area.station_name:
            continue
        for alias in (*area.aliases, area.station_name):
            for suffix in (' MRT', ' MRT STATION', '地铁站', '地铁', '地鐵站', '地鐵', '站'):
                raw = alias + suffix
                expected.setdefault(catalog.place_key(raw).replace(' ', ''), (raw, area))
    for raw, area in expected.values():
        bare = catalog.registered_area(raw)
        reference = catalog.station_reference(raw)
        assert reference.area == (bare if bare and bare.station_name else area)
        assert reference.assumed is bool(bare and bare.station_name)


def test_lookup_normalizes_only_query_and_never_partial_address(monkeypatch):
    original = catalog.place_key
    inputs = []

    def measured(text):
        inputs.append(text)
        return original(text)

    monkeypatch.setattr(catalog, 'place_key', measured)
    assert catalog.station_reference('Ｊｕｒｏｎｇ East MRT').query == 'JURONG EAST MRT STATION'
    assert inputs == ['Ｊｕｒｏｎｇ East MRT']
    assert catalog.station_reference('10 Jurong East MRT Road') is None
    assert catalog.station_reference('Jurong East MRT Exit A') is None
    assert catalog.station_reference('Future Park MRT').assumed is False
