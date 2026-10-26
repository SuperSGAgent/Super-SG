"""Bounded model-proposed names, provider-proven reference points, owned reuse.

No global place-name list, new coordinate authority or rental semantics. Proposed
expansions must preserve a lexical identity; cross-language names require an exact
provider match or further user evidence instead of guessing a location.
"""
import re
from datetime import UTC, datetime
from hashlib import sha256
from itertools import pairwise

from api.domain.location_catalog import place_key
from api.enrichment.domain import AddressResolution
from api.enrichment.providers import AddressProviderError
from api.services.location_references import (
    StationReferenceLookup,
)

# Facility terminology, not a registry of particular places or coordinates.
# A category translation is only a provider query; parent geography and the
# returned building's child name must still be independently verified.
CHILD_TERMS = (
    ("医学院", "school of medicine"),
    ("醫學院", "school of medicine"),
    ("工学院", "engineering"),
    ("工學院", "engineering"),
    ("会计学院", "school of accountancy"),
    ("會計學院", "school of accountancy"),
)


def child_search_name(child):
    return next((english for chinese, english in CHILD_TERMS if child == chinese), child)


def child_name_matches(building, child):
    name, key = place_key(building or ""), place_key(child_search_name(child))
    return name == key or name.startswith(key + " ") or (
        child in {english for _, english in CHILD_TERMS}
        and re.search(r"(?:^|\s)" + re.escape(key) + r"(?:$|\s|\()", name) is not None)


def contextual_child(raw):
    """Use an existing institution reference as context, never strip an address.

    No child-name registry: suffixes still need their own provider evidence and
    must fall near the independently resolved institution reference.
    """
    from api.domain.campus_references import campus_reference
    if re.search(r"\d", raw):
        return None
    words = raw.split()
    for boundary in range(len(words) - 1, 0, -1):
        parent = campus_reference(" ".join(words[:boundary]))
        child = " ".join(words[boundary:])
        if parent and len(place_key(child)) >= 5:
            return child, parent["query"]
    # Mixed-script names do not require a space between institution and child.
    for boundary in range(len(raw) - 1, 1, -1):
        parent = campus_reference(raw[:boundary].strip())
        child = raw[boundary:].strip()
        if parent and re.search(r"[\u3400-\u9fff]", child):
            return child, parent["query"]
    return None


def compatible_expansion(raw, proposed):
    a, b = place_key(raw), place_key(proposed)
    if not a or not b:
        return False
    if a == b:
        return True
    left, right = contextual_child(raw), contextual_child(proposed)
    if left and right and left[1] == right[1]:
        translated = child_search_name(left[0])
        if translated != left[0]:
            # Medical and engineering children of the same institution are not
            # interchangeable just because the parent name agrees.
            return child_name_matches(right[0], translated)
        return compatible_expansion(left[0], right[0])
    # Generic initialisms (KTPH) and abbreviated prefixes (uTown), not aliases.
    words = re.findall(r"[a-z]+", b)
    compact = re.sub(r"\W", "", a)
    if len(compact) >= 3 and compact == "".join(w[0] for w in words):
        return True
    return any(compact == left[0] + right for left, right in pairwise(words))


class DynamicPlaceLookup:
    def __init__(self, provider, alternatives=()):
        self.provider = provider
        self.alternatives = tuple(dict.fromkeys(alternatives))[:2]
        self.attempts = []

    def resolve(self, raw):
        from api.domain.campus_references import EXPLICIT_CAMPUS_QUERIES
        registered = EXPLICIT_CAMPUS_QUERIES.get(place_key(raw))
        if registered is not None:
            self.attempts.append(registered)
            result = self.provider.resolve(registered)
            if StationReferenceLookup._trusted(result):
                return result.model_copy(update={"query_text": raw})
        lookup = StationReferenceLookup(self.provider, max_candidate_attempts=1)
        self.rejected_alternatives = [q for q in self.alternatives if not compatible_expansion(raw, q)]
        alternatives = [q for q in self.alternatives if compatible_expansion(raw, q)]
        queries = [(raw, None)]
        for query in alternatives:
            scoped = contextual_child(query)
            queries.append(scoped if scoped else (query, None))
        child = contextual_child(raw)
        if child:
            translated = child_search_name(child[0])
            # Prefer an admitted fuller child name when supplied; otherwise a
            # generic category query stays fenced to the verified institution.
            if not alternatives:
                queries.insert(1, (translated, child[1]))
        last = None
        last_error = None
        for query, parent_query in dict.fromkeys(queries):
            if len(self.attempts) >= 4:
                break
            from api.domain.place_information import place_search_name
            self.attempts.append(query)
            try:
                result = lookup.resolve(place_search_name(query))
            except AddressProviderError as exc:
                # A failed literal spelling does not invalidate an admitted
                # alternate name. Keep the same bounded attempt/tool budget;
                # authentication failures never fan out to other spellings.
                if not exc.retryable:
                    raise
                last_error = exc
                continue
            if StationReferenceLookup._trusted(result) and self.context_matches(result, query, parent_query):
                return result.model_copy(update={"query_text": raw})
            last = result
            # A general faculty/category can find several institutions. Filter
            # using the separately measured parent, not lexical popularity or
            # the first search hit. Only one near, name-matching building may
            # be elected; its complete provider address is then reverified.
            if (parent_query and result.candidates and len(self.attempts) <= 2
                    and query in {english for _, english in CHILD_TERMS}):
                from api.domain.geo_math import distance_m
                parent = self.provider.resolve(parent_query)
                self.attempts.append(parent_query)
                if StationReferenceLookup._trusted(parent):
                    nearby = [c for c in result.candidates if child_name_matches(c.building, query)
                        and distance_m((c.latitude, c.longitude), (parent.latitude, parent.longitude)) <= 4000]
                    if len(nearby) == 1:
                        candidate = nearby[0]
                        precise = self.provider.resolve(candidate.address)
                        self.attempts.append(candidate.address)
                        if (StationReferenceLookup._trusted(precise)
                                and place_key(precise.standardized_address or "") == place_key(candidate.address)):
                            return precise.model_copy(update={"query_text": raw})
                # Do not silently return an arbitrary trusted result after its
                # contextual name or geography failed verification.
                continue
            # A name may identify one public complex with several buildings.
            # Require EVERY returned candidate to name that same complex. Do
            # not elect a building from arbitrary street/postal/partial results.
            candidates = result.candidates
            key = place_key(query)
            if not candidates or not all(place_key(c.building or "") == key or place_key(c.building or "").startswith(key + " ") for c in candidates):
                continue
            from api.domain.geo_math import distance_m
            if any(distance_m((c.latitude, c.longitude), (candidates[0].latitude, candidates[0].longitude)) > 600 for c in candidates):
                continue
            candidate = min(candidates, key=lambda c: (place_key(c.building or "") == key, c.building or "", c.address))
            if len(self.attempts) >= 4:
                continue
            precise = self.provider.resolve(candidate.address)
            self.attempts.append(candidate.address)
            if (StationReferenceLookup._trusted(precise)
                    and place_key(precise.standardized_address or "") == place_key(candidate.address)
                    and self.context_matches(precise, query, parent_query)):
                return precise.model_copy(update={"query_text": raw})
        if last_error is not None and last is None:
            raise last_error
        # A rejected contextual child must not escape as a trusted result.
        if last and not StationReferenceLookup._trusted(last):
            return last.model_copy(update={"query_text": raw})
        return AddressResolution(query_text=raw, precision="unresolved", ambiguous=False)

    def context_matches(self, result, child_query, parent_query):
        if parent_query is None:
            return True
        if not any(child_name_matches(c.building, child_query) for c in result.candidates):
            return False
        if len(self.attempts) >= 4:
            return False
        parent = self.provider.resolve(parent_query)
        self.attempts.append(parent_query)
        if not StationReferenceLookup._trusted(parent):
            return False
        from api.domain.geo_math import distance_m
        return distance_m((result.latitude, result.longitude), (parent.latitude, parent.longitude)) <= 4000


def reference_key(user_id, task_id, raw):
    # Public reference observations are still private to this owner/task. No
    # provider token or arbitrary model coordinate is accepted by this cache.
    return sha256(f"dynamic-place-v1:{user_id}:{task_id}:{raw}".encode()).hexdigest()


class OwnedPlaceLookup:
    """Read only trusted task observations; caller still fences revisions."""
    def __init__(self, session, *, user_id, task_id, provider):
        self.session, self.user_id, self.task_id, self.provider = session, user_id, task_id, provider

    def resolve(self, raw):
        from sqlalchemy import inspect

        from api.persistence.models import OwnedProviderResult
        from api.services.commutes import CommuteService
        if self.session is None or not self.user_id or not self.task_id:
            return self.provider.resolve(raw)
        now = datetime.now(UTC)
        service = CommuteService(self.session)
        task = service._owned_task(self.user_id, self.task_id)
        if task.status != "active":
            raise ValueError("PLACE.ACTIVE_TASK_REQUIRED")
        current = service.current_destinations(user_id=self.user_id, task_id=self.task_id)
        for row in sorted(current, key=lambda r: (not r.confirmed_by_user, -r.revision)):
            if row.raw_text != raw or row.expires_at <= now:
                continue
            result = AddressResolution(query_text=raw, standardized_address=row.standardized_address,
                postal_code=row.postal_code, latitude=row.latitude, longitude=row.longitude,
                precision=row.precision, ambiguous=row.ambiguous, candidates=row.candidates or [],
                provider=row.provider, provider_version=row.provider_version)
            if StationReferenceLookup._trusted(result):
                return result
        row = (self.session.get(OwnedProviderResult, reference_key(self.user_id, self.task_id, raw))
               if inspect(self.session.connection()).has_table("owned_provider_results") else None)
        if row and row.owner_user_id == self.user_id and row.kind == "task-place:common-elastic-v2" and row.expires_at and row.expires_at > now and row.payload:
            try:
                result = AddressResolution.model_validate(row.payload)
            except ValueError:
                result = None
            if result is not None and result.query_text == raw and StationReferenceLookup._trusted(result):
                return result
        return self.provider.resolve(raw)


def record_place(session, *, user_id, task_id, revision, raw, resolution):
    """Observation only, in the existing owned cache. No preference/geo write."""
    from datetime import timedelta

    from sqlalchemy import inspect
    from sqlalchemy.dialects.postgresql import insert

    from api.persistence.models import OwnedProviderResult
    from api.services.commutes import CommuteService
    if session is None or not user_id or not task_id or not StationReferenceLookup._trusted(resolution) or resolution.query_text != raw:
        return None
    if not inspect(session.connection()).has_table("owned_provider_results"):
        return None
    service = CommuteService(session)
    task = service._owned_task(user_id, task_id)
    service._require_revision(task, revision)
    if task.status != "active":
        raise ValueError("PLACE.ACTIVE_TASK_REQUIRED")
    key = reference_key(user_id, task_id, raw)
    now = datetime.now(UTC)
    # Do not extend freshness on repeated reads.
    existing = session.get(OwnedProviderResult, key)
    expires = now+timedelta(days=1)
    if existing and existing.expires_at and existing.expires_at > now:
        expires = min(expires, existing.expires_at)
        try:
            previous = AddressResolution.model_validate(existing.payload)
        except ValueError:
            previous = None
        if previous is not None and previous.query_text == raw and StationReferenceLookup._trusted(previous):
            return key
    statement = insert(OwnedProviderResult).values(cache_key=key,owner_user_id=user_id,
        kind="task-place:common-elastic-v2",payload=resolution.model_dump(mode="json"),
        expires_at=expires)
    session.execute(statement.on_conflict_do_update(index_elements=[OwnedProviderResult.cache_key],
        set_={"payload":statement.excluded.payload,"expires_at":statement.excluded.expires_at},
        where=OwnedProviderResult.owner_user_id==user_id))
    session.flush()
    return key
