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
    return adapter_for_key(
        snapshot.adapter_key, property_type_resolver=property_type_resolver
    )


def adapter_for_key(
    key: str, *, property_type_resolver: PropertyTypeResolver | None = None
) -> SiteAdapter:
    if key == "shichengzufang":
        return ShichengzufangAdapter(property_type_resolver=property_type_resolver)
    if key == "rentinsingapore":
        return RentInSingaporeAdapter()
    if key == "hozuko":
        return HozukoAdapter()
    raise AcquisitionError("ADAPTER.CONFIG_INVALID", "adapter is not registered")


def installed_snapshot(snapshot: SourceSnapshot) -> SourceSnapshot:
    """Resolve NEW jobs only; a claimed historical job must stay immutable."""
    adapter = network_adapter_for(snapshot)
    resolved = snapshot.model_copy(
        update={
            "adapter_version": adapter.adapter_version,
            "parser_version": adapter.parser_version,
        }
    )
    adapter.validate_snapshot(resolved)
    return resolved


__all__ = [
    "HozukoAdapter",
    "RentInSingaporeAdapter",
    "ShichengzufangAdapter",
    "SiteAdapter",
    "network_adapter_for",
]
