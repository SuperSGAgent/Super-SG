from typing import Protocol

from api.acquisition.domain import DiscoveryPage, ListingDetail, SourceSnapshot


class SiteAdapter(Protocol):
    key: str
    adapter_version: str
    parser_version: str
    allowed_domain: str

    def validate_snapshot(self, snapshot: SourceSnapshot) -> None: ...
    def validate_url(self, url: str) -> str: ...
    def discover(self, html: str, page_url: str) -> DiscoveryPage: ...
    def extract(self, html: str, detail_url: str) -> ListingDetail: ...
