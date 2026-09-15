from api.acquisition.adapters.base import SiteAdapter
from api.acquisition.adapters.hozuko import HozukoAdapter
from api.acquisition.adapters.rentinsingapore import RentInSingaporeAdapter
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
    if snapshot.adapter_key == "rentinsingapore":
        return RentInSingaporeAdapter()
    if snapshot.adapter_key == "hozuko":
        return HozukoAdapter()
    if snapshot.adapter_key == "99co_authorized":
        raise AcquisitionError(
            "ADAPTER.IMPORT_ONLY",
            "99.co accepts rights-cleared administrator-uploaded files only",
        )
    raise AcquisitionError("ADAPTER.CONFIG_INVALID", "adapter is not registered")


__all__ = [
    "HozukoAdapter",
    "RentInSingaporeAdapter",
    "ShichengzufangAdapter",
    "SiteAdapter",
    "network_adapter_for",
]
