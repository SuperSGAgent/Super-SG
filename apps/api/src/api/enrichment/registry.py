"""Audited server-owned sources, not a list of plausible provider names."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DatasetDefinition:
    provider: str
    key: str
    category: str
    dataset_id: str
    name: str
    url: str
    licence_url: str
    source_max_age_days: int = 730
    fetch_ttl_days: int = 7
    policy_version: str = "official-poi-v1"
    permitted_fields: tuple[str, ...] = (
        "OBJECTID",
        "NAME",
        "STATUS",
        "ADDRESS_MYENV",
        "FMEL_UPD_D",
    )
    retention: str = "Append-only permitted structural fields and content checksums; no contacts/photos."
    deletion: str = "Only a newer complete snapshot supersedes coverage; prior evidence remains historical."


HAWKER_DATASET = DatasetDefinition(
    provider="data.gov.sg",
    key="hawker-centres",
    category="hawker",
    dataset_id="d_4a086da0a5553be1d89383cd90d07ecd",
    name="NEA Hawker Centres (GEOJSON)",
    url="https://data.gov.sg/datasets/d_4a086da0a5553be1d89383cd90d07ecd/view",
    licence_url="https://data.gov.sg/open-data-licence",
)
DATASETS = {(HAWKER_DATASET.provider, HAWKER_DATASET.key): HAWKER_DATASET}
