"""Pure geographic reference math, with no business or provider dependency."""
from math import asin, cos, radians, sin, sqrt


def distance_m(a, b):
    lat1, lon1, lat2, lon2 = map(radians, (*a, *b))
    h = (
        sin((lat2 - lat1) / 2) ** 2
        + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    )
    return 6371008.8 * 2 * asin(sqrt(min(1, h)))
