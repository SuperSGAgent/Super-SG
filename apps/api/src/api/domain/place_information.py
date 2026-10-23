"""Stable provider query aliases only; no user-intent routing or answer renderer."""
from __future__ import annotations

# Reuse the same recognized school aliases as preference extraction. These are
# query expansions, not cached locations: all addresses still require a source.
SCHOOL_SEARCH_NAMES = {
    "SMU": "SINGAPORE MANAGEMENT UNIVERSITY",
    "NUS": "NATIONAL UNIVERSITY OF SINGAPORE",
    "NTU": "NANYANG TECHNOLOGICAL UNIVERSITY",
    "SUTD": "SINGAPORE UNIVERSITY OF TECHNOLOGY AND DESIGN",
    "SIT": "SINGAPORE INSTITUTE OF TECHNOLOGY",
    "SUSS": "SINGAPORE UNIVERSITY OF SOCIAL SCIENCES",
}


def place_search_name(query: str) -> str:
    return SCHOOL_SEARCH_NAMES.get(query.strip().upper(), query)
