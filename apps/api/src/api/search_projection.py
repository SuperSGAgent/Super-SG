from __future__ import annotations

import json

from api.persistence.session import session_scope
from api.services.search import rebuild_search_projection


def run() -> None:
    """Rebuild the disposable renter-search projection from authoritative facts."""
    with session_scope() as session:
        refreshed = rebuild_search_projection(session)
    print(json.dumps({"projection": "m05-v1", "refreshed": refreshed}))


if __name__ == "__main__":
    run()
