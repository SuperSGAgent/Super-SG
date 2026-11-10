"""Source-bound parsing at ingestion/backfill, never writes during retrieval.

The complete input digest also fences raw SQL/admin edits, property address/type
changes, and parser/reference-data changes. A miss falls back to the same parser;
unknown/conflicting/multiple-offer facts are not promoted to verified inventory.
"""
import hashlib
import json
from dataclasses import asdict, fields
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import inspect, select
from sqlalchemy.dialects.postgresql import insert

from api.domain.reference_points import ReferencePoint, origin_reference_points
from api.domain.rental_candidate_evidence import CandidateEvidence, inspect_candidate
from api.persistence.models import (
    ListingEvidenceProjection,
    ListingObservation,
    ListingSearchDocument,
)

_DOMAIN = Path(__file__).parents[1] / "domain"
_PARSER_INPUTS = ("rental_candidate_evidence.py", "reference_points.py", "location_catalog.py",
    "room_offer.py", "rental_offer_object.py", "advertised_offers.py", "listing_scope.py", "data/rail_names.json")
PARSER_VERSION = "candidate-v1:" + hashlib.sha256(Path(__file__).read_bytes() + b"".join((_DOMAIN / f).read_bytes() for f in _PARSER_INPUTS)).hexdigest()
# Source cache is deliberately context-free. Current-party qualification is a
# separate versioned RentalDecision bound to accepted state/catalog/owner, never
# persisted into the reusable observation bundle by parse/precompute.


def valid_origin_points(points):
    """Read legacy four-field and current source/access reference projections."""
    if not isinstance(points, list):
        return False
    required = {"query", "label", "basis", "source_field"}
    allowed = {f.name for f in fields(ReferencePoint)}
    for point in points:
        if not isinstance(point, dict) or not required <= point.keys() <= allowed:
            return False
        if not all(isinstance(point[k], str) for k in required):
            return False
        access = point.get("advertised_access_minutes")
        if access is not None and (isinstance(access, bool) or not isinstance(access, (int, float)) or not isfinite(access) or access < 0):
            return False
        if point.get("source_quote") is not None and not isinstance(point["source_quote"], str):
            return False
    return True


def inputs(document, observation):
    return {"title": document.title, "description": document.description,
        "listing_type": document.listing_type, "address": document.address,
        "metadata": observation.normalization_metadata or {}, "lease_term": observation.lease_term,
        "observed_at": observation.observed_at.isoformat()}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def parse(value, *, include_origin=True):
    facts = inspect_candidate(**{k:v for k,v in value.items() if k not in {"address", "observed_at"}})
    facts = facts.model_copy(update={"observed_at": datetime.fromisoformat(value["observed_at"])})
    # These diagnostic fields are intentionally excluded from public DTOs, but
    # the private projection must preserve them or screening meaning changes.
    payload = facts.model_dump(mode="json") | {"privacy_conflict": facts.privacy_conflict,
        "offer_object": facts.offer_object.model_dump(mode="json"),
        "multiple_addresses": facts.multiple_addresses,
        "source_tags": [tag.model_dump(mode="json") for tag in facts.source_tags],
        "source_scope": facts.source_scope.model_dump(mode="json"),
        "advertised_offers": [o.model_dump(mode="json") for o in facts.advertised_offers]}
    metadata = value["metadata"]
    source = metadata.get("source_details") or {}
    evidence = metadata.get("source_evidence") or {}
    return {"facts": payload,
        "location_texts": [value["address"] or "", *(v for v in (source.get("mrt"), evidence.get("address")) if isinstance(v,str) and v.strip())],
        "origin_points": [asdict(point) for point in origin_reference_points(value["address"], metadata,
            title=value["title"], description=value["description"])] if include_origin else None}


def load_bundles(session, documents):
    from api.services.comparison_deadline import work_checkpoint
    work_checkpoint()
    if not documents:
        return {}
    selected = {d.observation_id:d for d in documents}
    available = inspect(session.connection()).has_table("listing_evidence_projections")
    statement = select(ListingObservation, ListingEvidenceProjection).outerjoin(ListingEvidenceProjection,
        ListingEvidenceProjection.observation_id == ListingObservation.id) if available else select(ListingObservation)
    rows = session.execute(statement.where(ListingObservation.id.in_(selected))).all()
    result = {}
    stats = session.info.setdefault("evidence_projection_stats", {"hits":0,"misses":0})
    for row in rows:
        work_checkpoint()
        observation, cache = row[0], row[1] if available else None
        document = selected[observation.id]
        value = inputs(document, observation)
        valid = cache and cache.parser_version == PARSER_VERSION and cache.input_sha256 == digest(value)
        bundle = cache.payload if valid else None
        try:
            if bundle is None:
                raise ValueError("cache miss")
            CandidateEvidence.model_validate(bundle["facts"])
            if not isinstance(bundle["location_texts"], list) or not isinstance(bundle["origin_points"], list):
                raise TypeError("invalid projection")
            if not valid_origin_points(bundle["origin_points"]):
                raise TypeError("invalid reference projection")
        except (KeyError, TypeError, ValueError, ValidationError):
            bundle, valid = parse(value, include_origin=False), False
        stats["hits" if valid else "misses"] += 1
        # DB-backed normalized input is not taken from reusable parser cache.
        result[document.listing_id] = {**bundle, "observed_source": {
            "observation_id": str(observation.id), "currency": observation.currency,
            "asking_rent": str(observation.asking_rent) if observation.asking_rent is not None else None,
            "source_provenance": observation.source_provenance,
            "normalization_metadata": observation.normalization_metadata or {}}}
    work_checkpoint()
    session.info["evidence_projection_readview"] = result
    return result


def precompute(session, listing_id=None):
    """Call after source flush, or explicitly backfill; same caller transaction."""
    if not inspect(session.connection()).has_table("listing_evidence_projections"):
        return 0  # Older-schema migration tests/readers have no cache authority.
    statement = select(ListingSearchDocument)
    if listing_id is not None:
        statement = statement.where(ListingSearchDocument.listing_id == listing_id)
    count = 0
    for document in session.scalars(statement.execution_options(populate_existing=True)):
        observation = session.get(ListingObservation, document.observation_id, populate_existing=True)
        if observation is None:
            continue
        value = inputs(document, observation)
        fingerprint = digest(value)
        old = session.get(ListingEvidenceProjection, observation.id)
        if old and old.parser_version == PARSER_VERSION and old.input_sha256 == fingerprint:
            continue
        statement = insert(ListingEvidenceProjection).values(observation_id=observation.id,
            parser_version=PARSER_VERSION, input_sha256=fingerprint, payload=parse(value), computed_at=datetime.now(UTC))
        session.execute(statement.on_conflict_do_update(index_elements=[ListingEvidenceProjection.observation_id],
            set_={k:getattr(statement.excluded,k) for k in ("parser_version","input_sha256","payload","computed_at")}))
        count += 1
    return count
