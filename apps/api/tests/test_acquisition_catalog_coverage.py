"""Independent completeness regressions: frozen fake HTTP, no database/provider."""

import copy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from api.acquisition.adapters import installed_snapshot
from api.acquisition.adapters.shichengzufang import ShichengzufangAdapter
from api.acquisition.domain import (
    AcquisitionError,
    ClaimedJob,
    DiscoveryPage,
    FetchResponse,
    JobParameters,
    ListingDetail,
    SourceSnapshot,
)
from api.acquisition.service import AcquisitionRunner, failure_status

BASE = "https://www.shichengzufang.com"
NOW = datetime(2026, 10, 27, tzinfo=UTC)
EMPTY = '<h1 class="category-identity__title">单间租房</h1><section class="member-empty listing-empty">没有符合条件的广告</section>'
HOME = "".join(
    f'<a href="/{path}">{label}12 条在线</a>'
    for path, label in (
        ("c15", "单间租房"), ("c52", "床位出租"),
        ("c17", "整套租房"), ("c37", "短期租房"),
        ("c49", "房屋出售"), ("c50", "商用出租"),
    )
)


class MemoryRepository:
    def __init__(self):
        self.accepted = []
        self.checkpoints = []
        self.events = []
        self.status = None

    def latest_payload(self, *_args):
        return None

    def accept_revision(self, **values):
        self.accepted.append(values["external_id"])
        return "item", True

    def heartbeat(self, *_args):
        self.checkpoints.append(copy.deepcopy(_args[-1]))
        return True

    def add_event(self, _job, kind, payload):
        self.events.append((kind, payload))

    def commit(self):
        pass

    def rollback(self):
        pass

    def transition(self, _job, _owner, status):
        self.status = status


class MemoryStorage:
    def put(self, **values):
        return SimpleNamespace(
            bucket=values["bucket"], path=values["path"], sha256="a" * 64,
            byte_size=len(values["content"]), content_type=values["content_type"],
        )


def card(identity, label="单间租房"):
    return f'<h1 class="category-identity__title">{label}</h1><article class="node-card"><a href="/{identity}">Room</a></article>'


def detail():
    return ('<h1 class="listing-title">Room</h1><div class="listing-address">Kent Ridge</div>'
            '<time class="published-at">2026-10-26T23:00:00Z</time>')


def run(pages, *, start="/c15", adapter=None, checkpoint=None, parameters=None, repository=None):
    adapter = adapter or ShichengzufangAdapter()
    repository = repository or MemoryRepository()
    fetches = []

    def fetch(url):
        fetches.append(url)
        value = pages[url.removeprefix(BASE)]
        if isinstance(value, tuple):
            body, content_type = value
        else:
            body, content_type = value, "text/html"
        return FetchResponse(url, 200, body.encode(), content_type)

    job = ClaimedJob(
        id="job", source_id="source",
        snapshot=SourceSnapshot(adapter_version="1.2.0", parser_version=adapter.parser_version,
                                start_url=BASE + start),
        parameters=JobParameters(request_interval_ms=250, published_from=NOW-timedelta(days=1),
                                 published_to=NOW, **(parameters or {})),
        checkpoint=checkpoint or {}, lease_owner="worker", lease_expires_at=NOW+timedelta(minutes=1),
    )
    AcquisitionRunner(repository, adapter, SimpleNamespace(fetch=fetch), MemoryStorage(),
                      bucket="fixture", lease_seconds=60, sleep=lambda _: None).execute(job)
    return repository, fetches


def test_mixed_parent_routes_through_source_home_and_all_residential_categories():
    pages = {
        "/c31": '<a href="/">狮城租房网</a>' + card("999"),
        "/": HOME + card("998"),
        "/c15": card("100"), "/c52": card("100", "床位出租"),
        "/c17": card("101", "整套租房"), "/c37": EMPTY.replace("单间租房", "短期租房"),
        "/100": detail(), "/101": detail(),
    }
    repo, fetches = run(pages, start="/c31")
    assert repo.accepted == ["100", "101"]
    assert fetches.count(BASE + "/100") == 1
    for path in ("/c31", "/", "/c15", "/c52", "/c17", "/c37"):
        assert fetches.count(BASE + path) == 2
    final = repo.checkpoints[-1]
    assert final["coverage_complete"] is True
    assert final["source_coverage_complete"] is True
    assert final["item_count"] == 2
    assert len(final["catalog_page_evidence"]) == 12
    assert final["catalog_routes"]["1:" + BASE + "/"] == {
        label: BASE + path for label, path in (
            ("单间租房", "/c15"), ("床位出租", "/c52"),
            ("整套租房", "/c17"), ("短期租房", "/c37"),
        )
    }
    assert not any(path in url for url in fetches for path in ("/999", "/998", "/c49", "/c50"))


@pytest.mark.parametrize("html", ["<h1>Maintenance</h1>", "<h1>Login</h1>", '<a href="/123">unrelated</a>'])
def test_invalid_catalog_cannot_claim_empty_coverage(html):
    with pytest.raises(AcquisitionError) as error:
        run({"/c15": html})
    assert error.value.code in {"ADAPTER.CATALOG_INVALID", "ADAPTER.CATALOG_SCOPE_UNSUPPORTED"}
    assert failure_status(error.value) == "paused"


def test_wrong_mime_fails_even_if_body_has_listing_cards():
    with pytest.raises(AcquisitionError, match="not HTML"):
        run({"/c15": (card("100"), "text/plain")})


@pytest.mark.parametrize("query", ["?category2_id=15", "?days=7", "?tag=near_mrt", "?page=2"])
def test_mixed_parent_filters_never_silently_expand(query):
    with pytest.raises(AcquisitionError) as error:
        run({"/c31" + query: EMPTY}, start="/c31" + query)
    assert error.value.code == "ADAPTER.CATALOG_SCOPE_UNSUPPORTED"


def test_home_frontier_rejects_missing_conflicting_or_wrong_origin_labels():
    adapter = ShichengzufangAdapter()
    for html in (
        HOME.replace("短期租房", "unknown"),
        HOME + '<a href="/c999">短期租房</a>',
        HOME.replace('href="/c15"', 'href="https://evil.example/c15"'),
        HOME.replace("单间租房12 条在线", "单间租房出售"),
    ):
        with pytest.raises(AcquisitionError):
            adapter.discover(html, BASE + "/")


@pytest.mark.parametrize("next_url", ["/c31?page=2", "/c15?tag=changed&page=2", "/c15?page=1", "/c15?page=3"])
def test_pagination_never_changes_scope_regresses_or_skips(next_url):
    page = ShichengzufangAdapter().discover(card("100") + f'<a rel="next" href="{next_url}">Next</a>', BASE + "/c15")
    assert page.pagination_anomaly is True
    assert page.next_page_url is None


def test_disabled_next_cannot_hide_an_active_regressive_link():
    page = ShichengzufangAdapter().discover(
        card("100") + '<a rel="next" href="?page=1">Next</a><a class="next disabled" href="?page=2">Next</a>',
        BASE + "/c15?page=2",
    )
    assert page.pagination_anomaly is True


def test_repeated_membership_at_advancing_url_is_incomplete():
    pages = {"/c15": card("100") + '<a rel="next" href="?page=2">Next</a>',
             "/c15?page=2": card("100"), "/100": detail()}
    repo = MemoryRepository()
    with pytest.raises(AcquisitionError) as error:
        run(pages, repository=repo)
    assert error.value.retryable is True
    assert error.value.code == "SOURCE.PAGINATION_UNSTABLE"
    assert repo.status is None
    assert not any(c.get("coverage_complete") for c in repo.checkpoints)


class PublicationAdapter:
    parser_version = "fixture"

    def validate_snapshot(self, _snapshot):
        pass

    def validate_url(self, url):
        return url

    def discover(self, _html, url):
        page = int(url.rsplit("=", 1)[1]) if "page=" in url else 1
        return DiscoveryPage(
            listing_urls=(BASE + f"/old{page}", BASE + f"/unknown{page}") if page < 3 else (BASE + "/eligible",),
            next_page_url=BASE + f"/c15?page={page+1}" if page < 3 else None,
        )

    def extract(self, _html, url):
        identity = url.rsplit("/", 1)[1]
        return ListingDetail(
            external_id=identity, source_url=url, title="Room", address="Kent Ridge",
            source_published_at=None if "unknown" in identity else NOW-timedelta(days=3) if "old" in identity else NOW-timedelta(hours=1),
        )


def test_two_old_plus_unknown_pages_never_hide_a_later_eligible_item():
    pages = {path: "html" for path in ("/c15", "/c15?page=2", "/c15?page=3", "/old1", "/old2", "/unknown1", "/unknown2", "/eligible")}
    repo, fetches = run(pages, adapter=PublicationAdapter())
    assert repo.accepted == ["eligible"]
    assert fetches.count(BASE + "/c15?page=3") == 2
    assert repo.checkpoints[-1]["coverage_complete"] is True
    assert repo.checkpoints[-1]["missing_published_at_count"] == 2


@pytest.mark.parametrize("explicit_progress", [False, True])
def test_mid_page_resume_completes_admitted_page_without_spending_page_cap_twice(explicit_progress):
    checkpoint = {
        "processed_urls": [BASE + "/100"], "processed_external_ids": ["100"],
        "item_count": 1, "page_count": 1, "pass_page_count": 1,
        "next_page_url": BASE + "/c15", "current_pass_pages": [],
    }
    if explicit_progress:
        checkpoint["in_progress_page"] = BASE + "/c15"
    repo, fetches = run({"/c15": card("100") + card("101"), "/101": detail()},
                        checkpoint=checkpoint, parameters={"page_limit": 1})
    assert repo.accepted == ["101"]
    assert fetches == [BASE + "/c15", BASE + "/101"]
    assert repo.checkpoints[-1]["page_count"] == 1
    assert repo.checkpoints[-1]["item_count"] == 2


def test_page_cap_does_not_expand_to_another_category_or_page():
    repo, fetches = run({"/c15": card("100") + '<a rel="next" href="?page=2">Next</a>', "/100": detail()},
                        parameters={"page_limit": 1})
    assert fetches == [BASE + "/c15", BASE + "/100"]
    assert repo.checkpoints[-1]["coverage_complete"] is False


def test_source_identity_deduplicates_even_when_url_paths_are_aliases():
    class Aliases(PublicationAdapter):
        def discover(self, _html, _url):
            return DiscoveryPage(listing_urls=(BASE + "/alias-a", BASE + "/alias-b"))

        def extract(self, _html, url):
            return ListingDetail(external_id="same", source_url=url, title="Room", address="Kent Ridge",
                                 source_published_at=NOW-timedelta(hours=1))

    repo, _ = run({"/c15": "html", "/alias-a": "html", "/alias-b": "html"}, adapter=Aliases())
    assert repo.accepted == ["same"]
    assert repo.checkpoints[-1]["item_count"] == 1


@pytest.mark.parametrize("accepted_before_interruption", [0, 1])
def test_actual_saved_mid_page_checkpoint_resumes_to_the_uninterrupted_id_set(accepted_before_interruption):
    class Interrupted(MemoryRepository):
        def commit(self):
            if self.checkpoints and len(self.accepted) == accepted_before_interruption:
                raise RuntimeError("simulated worker exit after durable checkpoint")

    pages = {"/c15": card("100") + card("101"), "/100": detail(), "/101": detail()}
    first = Interrupted()
    with pytest.raises(RuntimeError, match="simulated worker exit"):
        run(pages, repository=first, parameters={"page_limit": 1})
    saved = first.checkpoints[-1]
    assert saved["in_progress_page"] == BASE + "/c15"
    resumed, _ = run(pages, checkpoint=saved, parameters={"page_limit": 1})
    uninterrupted, _ = run(pages, parameters={"page_limit": 1})
    assert set(first.accepted + resumed.accepted) == set(uninterrupted.accepted) == {"100", "101"}
    assert resumed.checkpoints[-1]["page_count"] == 1


def test_tracking_aliases_and_sidebar_ads_do_not_count_as_distinct_items():
    page = ShichengzufangAdapter().discover(
        card("100") + card("100?tracking=1") + '<a class="category-side-item" href="/999">ad</a>', BASE + "/c15")
    assert page.listing_urls == (BASE + "/100",)


def test_manual_child_is_complete_only_for_its_exact_scope():
    repo, fetches = run({"/c15?tag=quiet": card("100"), "/100": detail()}, start="/c15?tag=quiet")
    assert repo.checkpoints[-1]["coverage_complete"] is True
    assert repo.checkpoints[-1]["source_coverage_complete"] is False
    assert fetches.count(BASE + "/c15?tag=quiet") == 2
    assert BASE + "/" not in fetches


@pytest.mark.parametrize("path,label", [("/c49", "房屋出售"), ("/c50", "商用出租"), ("/c544", "商用出售")])
def test_sales_and_commercial_cannot_be_admitted_as_manual_rental_scope(path, label):
    with pytest.raises(AcquisitionError) as error:
        run({path: card("100", label)}, start=path)
    assert error.value.code == "ADAPTER.CATALOG_SCOPE_UNSUPPORTED"


def test_numeric_category_url_is_not_itself_a_rental_scope_certificate():
    adapter = ShichengzufangAdapter()
    with pytest.raises(AcquisitionError, match="verified residential rental label"):
        adapter.discover('<article class="node-card"><a href="/100">Room</a></article>', BASE + "/c999")
    # Actual source labels, not a hardcoded category ID whitelist, establish a
    # manual child's narrow scope. It still cannot advance a source watermark.
    assert adapter.discover(card("100"), BASE + "/c999").catalog_label == "单间租房"


def test_child_label_must_match_the_source_link_that_admitted_the_category():
    pages = {"/": HOME, "/c15": card("100"), "/100": detail(), "/c52": card("101")}
    with pytest.raises(AcquisitionError, match="differs from admitted"):
        run(pages, start="/")


def test_full_fifty_card_page_without_navigation_is_not_exhaustion():
    adapter = ShichengzufangAdapter()
    html = "".join(card(str(identity)) for identity in range(100, 150))
    with pytest.raises(AcquisitionError, match="lost pagination"):
        adapter.discover(html, BASE + "/c15")
    terminal = '<ul class="pagination"><li class="page-item next disabled"><span>Next</span></li></ul>'
    assert adapter.discover(html + terminal, BASE + "/c15").pagination_anomaly is False


def test_forward_page_controls_without_recognized_next_are_incomplete():
    html = card("100") + '<ul class="pagination"><li><a href="?page=2">2</a></li></ul>'
    assert ShichengzufangAdapter().discover(html, BASE + "/c15").pagination_anomaly is True


@pytest.mark.parametrize("navigation", [
    '<a rel="next" href="?page=2">Next</a>',
    '<ul class="pagination"><li><a href="?page=2">2</a></li></ul>',
])
def test_explicit_empty_cannot_supply_an_unbounded_forward_frontier(navigation):
    repo = MemoryRepository()
    with pytest.raises(AcquisitionError, match="contradicts active forward"):
        run({"/c15": EMPTY + navigation}, repository=repo)
    assert repo.status is None
    assert not any(c.get("coverage_complete") for c in repo.checkpoints)


def test_standalone_explicit_empty_manual_scope_remains_valid():
    repo, fetches = run({"/c15": EMPTY})
    assert fetches == [BASE + "/c15", BASE + "/c15"]
    assert repo.checkpoints[-1]["coverage_complete"] is True
    assert repo.checkpoints[-1]["source_coverage_complete"] is False


def test_old_snapshot_is_immutable_and_cannot_resume_under_new_adapter():
    old = SourceSnapshot(adapter_version="1.1.0", parser_version="shichengzufang-html-v6", start_url=BASE + "/c31")
    frozen = old.model_dump(mode="json")
    with pytest.raises(AcquisitionError) as error:
        ShichengzufangAdapter().validate_snapshot(old)
    assert error.value.code == "ADAPTER.VERSION_MISMATCH"
    current = installed_snapshot(old)
    assert current.adapter_version == "1.2.0"
    assert old.model_dump(mode="json") == frozen
    assert current.start_url == old.start_url
