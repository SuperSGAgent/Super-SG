from api.acquisition.adapters.base import SiteAdapter
from api.acquisition.adapters.shichengzufang import ShichengzufangAdapter
from api.acquisition.domain import AcquisitionError, SourceSnapshot
from api.acquisition.property_type import PropertyTypeResolver


def network_adapter_for(
    snapshot: SourceSnapshot,
    *,
    property_type_resolver: PropertyTypeResolver | None = None,
) -> SiteAdapter:
    if snapshot.adapter_key == "shichengzufang":
        return ShichengzufangAdapter(property_type_resolver=property_type_resolver)
    if snapshot.adapter_key == "propertyguru_rss":
        raise AcquisitionError(
            "ADAPTER.IMPORT_ONLY",
            "PropertyGuru RSS accepts administrator-uploaded files only",
        )
    raise AcquisitionError("ADAPTER.CONFIG_INVALID", "adapter is not registered")


__all__ = ["ShichengzufangAdapter", "SiteAdapter", "network_adapter_for"]
