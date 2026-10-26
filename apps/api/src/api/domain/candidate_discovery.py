"""Rental discovery metadata, not a second matcher or verified-match authority."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

INDEX_SIZE = 96


def discovery_identity(state):
    """Read coverage survives soft reranking; suitability never uses this key."""
    from api.domain.preference_identity import state_identity
    return state_identity(state.model_copy(update={
        'values': tuple(v for v in state.values if v.strength == 'hard')}))


class ComparisonHistory(BaseModel):
    """Owned prior work, not reusable current route facts or changed needs."""
    model_config = ConfigDict(extra="forbid")
    preference_identity: str
    catalog_revision: str
    listing_ids: tuple[UUID, ...] = Field(max_length=96)


class DiscoveryHistory(BaseModel):
    """Previously read IDs, not eligibility or reusable current offer facts."""
    model_config = ConfigDict(extra="forbid")
    preference_identity: str
    catalog_revision: str
    detailed_listing_ids: tuple[UUID, ...] = Field(max_length=256)


class CandidateHint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    listing_id: UUID
    observation_id: UUID
    title: str
    address: str | None
    scope: str | None
    advertised_monthly_field: str | None
    hard_failures: tuple[str, ...]


def discovery_index(rows, *, offset=0):
    """All ranked rows participate; expose bounded, explicitly pageable metadata.

    The raw advertised field is NOT a comparable party quote. Expand an ID for
    restrictions/price basis before recommending. No eligibility is invented here.
    """
    page = rows[offset:offset + INDEX_SIZE]
    hints = [CandidateHint(
        listing_id=r.listing_id, observation_id=r.observation_id,
        title=r.title[:140], address=r.address,
        scope=r.advisor_evidence.privacy if r.advisor_evidence else None,
        advertised_monthly_field=str(r.monthly_rent_sgd) if r.monthly_rent_sgd is not None else None,
        hard_failures=tuple(str(reason.code) for reason in r.hard_failure_reasons),
    ).model_dump(mode="json") for r in page]
    end = offset + len(page)
    return {"candidate_index": hints,
            "candidate_index_next_offset": end if end < len(rows) else None,
            "discovery_coverage": {"ranked_candidates": len(rows), "index_offset": offset,
                "index_count": len(hints), "index_complete": offset == 0 and end == len(rows),
                "detailed_or_routed_all": False},
            "candidate_index_instruction": "Discovery hints are observed IDs, not verified matches or comparable prices. Read useful IDs for restrictions/party-price basis; choose beyond the first detailed cards. Use candidate_index_next_offset for further discovery within budget; unexamined is not unsuitable."}
