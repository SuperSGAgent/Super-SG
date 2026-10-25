"""Choose within measured reference endpoints, never claim global/doorstep best."""

from dataclasses import dataclass

from api.commute.comparison import compare_itineraries
from api.commute.domain import RouteResult
from api.domain.reference_points import ReferencePoint
from api.enrichment.domain import AddressResolution


@dataclass(frozen=True)
class MeasuredReference:
    point: ReferencePoint
    origin: AddressResolution
    result: RouteResult
    cache_hit: bool = False

    @property
    def mean_minutes(self):
        return compare_itineraries([r.model_dump(mode="json") for r in self.result.itineraries])["mean_minutes"]


def choose_measured_reference(results: list[MeasuredReference]) -> MeasuredReference:
    # Compare same-scenario provider means; advertised access is only a tie-break,
    # never added as a verified walking leg or counted toward a hard time goal.
    return min(results, key=lambda r: (
        r.mean_minutes, r.point.advertised_access_minutes is None,
        r.point.advertised_access_minutes or 0))
