"""Bounded model-proposed names, provider-proven reference points, owned reuse.

No global place-name list, new coordinate authority or rental semantics. Proposed
expansions must preserve a lexical identity; cross-language names require an exact
provider match or further user evidence instead of guessing a location.
"""
import re
import unicodedata
from datetime import UTC, datetime
from hashlib import sha256
from itertools import combinations, pairwise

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
    ("商学院", "business school"),
    ("商學院", "business school"),
    ("计算机学院", "school of computing"),
    ("計算機學院", "school of computing"),
)


def child_category(child):
    """Facility suffixes are query semantics, never named-campus aliases."""
    key = place_key(child)
    return next((english for chinese, english in CHILD_TERMS
        if key.endswith((place_key(chinese), " " + place_key(english)))
        or key == place_key(english)), None)


def child_search_name(child):
    category = child_category(child)
    return category if category and re.search(r"[\u3400-\u9fff]", child) else child


def child_components(building):
    # Splitting also retains exact outer components in nested source labels,
    # e.g. INSTITUTION (SCHOOL OF COMPUTING (COM1)).
    return tuple(place_key(part) for part in re.split(
        r"[()]", unicodedata.normalize("NFKC", building or "")) if part.strip())


def exact_child_identity(building, child):
    key = place_key(child_search_name(child))
    components = child_components(building)
    if key in components:
        return key
    category = child_category(child)
    identities = {part for part in components if category and child_category(part) == category}
    return next(iter(identities)) if key == place_key(category or "") and len(identities) == 1 else None


def child_name_matches(building, child):
    name, key = place_key(building or ""), place_key(child_search_name(child))
    if name == key or name.startswith(key + " "):
        return True
    # A source may wrap a full child identity in the parent building name, e.g.
    # INSTITUTION (BLOCK) (SCHOOL NAME). Match whole components, not substrings.
    return exact_child_identity(building, child) is not None


def child_parent_matches(building, parent_query):
    from api.domain.campus_references import campus_reference
    # An explicitly different institution cannot be rescued by proximity. An
    # absent institution label still needs the independent geographic fence.
    return all(reference is None or reference["query"] == parent_query
        for component in child_components(building)
        for reference in (campus_reference(component),))



def normalize_institution_connector(raw):
    """Normalize relation grammar only after an independently known parent.

    Preserve the child's name; neither global 的 removal nor a campus-main
    substitution is allowed. Addresses with digits retain their exact spelling.
    """
    from api.domain.campus_references import campus_reference
    if re.search(r"\d", raw):
        return raw
    for boundary in range(len(raw) - 1, 1, -1):
        prefix = raw[:boundary].strip()
        if campus_reference(prefix) is None:
            continue
        suffix = raw[boundary:]
        connector = re.fullmatch(r"\s*(?:的\s*|['’]s\s+)(?P<child>.+)", suffix, re.IGNORECASE)
        if connector and connector['child'].strip():
            return prefix + ' ' + connector['child'].strip()
    return raw


def same_reference_intent(left, right):
    # A narrow syntactic relation equivalence, not arbitrary semantic similarity.
    return place_key(normalize_institution_connector(left)) == place_key(normalize_institution_connector(right))

def contextual_child(raw):
    """Use an existing institution reference as context, never strip an address.

    No child-name registry: suffixes still need their own provider evidence and
    must fall near the independently resolved institution reference.
    """
    from api.domain.campus_references import campus_reference
    raw = normalize_institution_connector(raw)
    if re.search(r"\d", raw):
        return None
    words = raw.split()
    for boundary in range(len(words) - 1, 0, -1):
        parent = campus_reference(" ".join(words[:boundary]))
        child = " ".join(words[boundary:])
        if parent and len(place_key(child)) >= 5:
            return child, parent["query"]
    # Model search proposals may put the same explicit institution last. This
    # only normalizes query context; it cannot add an institution to user needs.
    for boundary in range(1, len(words)):
        parent = campus_reference(" ".join(words[boundary:]))
        child = " ".join(words[:boundary])
        if parent and len(place_key(child)) >= 5:
            return child, parent["query"]
    # Mixed-script names do not require a space between institution and child.
    for boundary in range(len(raw) - 1, 1, -1):
        parent = campus_reference(raw[:boundary].strip())
        child = raw[boundary:].strip()
        if parent and re.search(r"[\u3400-\u9fff]", child):
            return child, parent["query"]
        parent = campus_reference(raw[boundary:].strip())
        child = raw[:boundary].strip()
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
            return (child_category(right[0]) == child_category(translated)
                    and child_name_matches(right[0], translated))
        return compatible_expansion(left[0], right[0])
    # Generic initialisms (KTPH) and abbreviated prefixes (uTown), not aliases.
    words = re.findall(r"[a-z]+", b)
    compact = re.sub(r"\W", "", a)
    if len(compact) >= 3 and compact == "".join(w[0] for w in words):
        return True
    return any(compact == left[0] + right for left, right in pairwise(words))


def named_child_relation(raw):
    """Explicit query structure, never a campus alias or resolved reference.

    Unknown parents may propose a child search, but cannot publish that child
    without the provider's complete parent/child identity and address proof.
    """
    if re.search(r'\d', raw):
        return None
    parts = re.split(r"\s*的\s*|['’]s\s+", raw, flags=re.IGNORECASE)
    if len(parts) != 2:
        return None
    parent, child = (part.strip() for part in parts)
    if (len(place_key(parent)) < 2 or len(place_key(child)) < 5
            or place_key(parent) == place_key(child)
            or any(not re.fullmatch(r"[\w .’'-]+", part) for part in (parent, child))):
        return None
    return parent, child


def relation_candidate_identity(candidate, relation):
    """Both names must occur as complete provider components, not substrings."""
    parent, child = relation
    components = child_components(candidate.building)
    key = place_key(child)
    if key not in components:
        return None
    parents = [component for component in components if component != key
        and compatible_expansion(parent, component)]
    return (parents[0], key) if len(parents) == 1 else None


class PlaceLookupAttemptLimit(AddressProviderError):
    code = "PLACE.LOOKUP_ATTEMPT_LIMIT"
    retryable = False


class DestinationPlaceLookup:
    """Reuse the admitted endpoint policy with one actual-provider call allowance."""
    def __init__(self, provider, alternatives=()):
        self.provider = provider
        self.alternatives = alternatives
        self.attempts = []
        self.rejected_alternatives = []

    def resolve(self, raw):
        from api.services.conversation_commutes import DestinationLookup
        from api.services.location_references import DestinationReferenceLookup
        owner = self
        class TrackedProvider:
            def resolve(self, query):
                if len(owner.attempts) >= 4:
                    raise PlaceLookupAttemptLimit("Destination lookup attempt allowance exhausted")
                owner.attempts.append(query)
                return owner.provider.resolve(query)
        self.rejected_alternatives = [query for query in self.alternatives
            if not compatible_expansion(raw, query)]
        return DestinationLookup(DestinationReferenceLookup(TrackedProvider(),
            max_candidate_attempts=1, alternatives=self.alternatives)).resolve(raw)


class DynamicPlaceLookup:
    def __init__(self, provider, alternatives=(), *, destination_reference=False):
        self.provider = provider
        self.alternatives = tuple(dict.fromkeys(alternatives))[:2]
        self.attempts = []
        self.destination_reference = destination_reference
        self.rejected_alternatives = []

    def resolve(self, raw):
        from api.domain.bilingual_places import bilingual_place
        from api.domain.campus_references import EXPLICIT_CAMPUS_QUERIES, campus_query
        bilingual = bilingual_place(raw)
        if bilingual is not None:
            # Exact independently sourced identity outranks a model spelling.
            # Reuse the same bounded resolver, but never trust a different
            # building merely because the provider returned one coordinate.
            self.rejected_alternatives = [q for q in self.alternatives
                if bilingual_place(q) != bilingual]
            lookup = DynamicPlaceLookup(self.provider)
            result = lookup._resolve_named_building(bilingual.name)
            self.attempts.extend(lookup.attempts)
            return result.model_copy(update={'query_text': raw})
        # Personal commute endpoints share the existing reversible campus
        # reference policy used by search_locality. Generic place-information
        # queries still cannot substitute a main campus for the user's place.
        registered = (campus_query(raw) if self.destination_reference else
            EXPLICIT_CAMPUS_QUERIES.get(place_key(raw)))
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
        relation = named_child_relation(raw) if child is None else None
        if relation:
            # A child-only spelling is a hypothesis, not a parentless result.
            # The complete provider composite and address roundtrip below are
            # mandatory even if this search returns a trusted-shaped point.
            queries.insert(1, (relation[1], None))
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
            if relation:
                last = result
                if len(result.candidates) != 1 or len(self.attempts) >= 4:
                    continue
                candidate = result.candidates[0]
                identity = relation_candidate_identity(candidate, relation)
                if identity is None:
                    continue
                self.attempts.append(candidate.address)
                precise = self.provider.resolve(candidate.address)
                if (StationReferenceLookup._trusted(precise)
                        and place_key(precise.standardized_address or '') == place_key(candidate.address)
                        and len(precise.candidates) == 1
                        and place_key(precise.candidates[0].address) == place_key(candidate.address)
                        and relation_candidate_identity(precise.candidates[0], relation) == identity
                        and child_components(precise.candidates[0].building) == child_components(candidate.building)
                        and (precise.latitude, precise.longitude) == (candidate.latitude, candidate.longitude)
                        and (precise.candidates[0].latitude, precise.candidates[0].longitude)
                            == (precise.latitude, precise.longitude)):
                    return precise.model_copy(update={'query_text': raw})
                continue
            if StationReferenceLookup._trusted(result) and self.context_matches(result, query, parent_query):
                return result.model_copy(update={"query_text": raw})
            last = result
            # A general faculty/category can find several institutions. Filter
            # using the separately measured parent, not lexical popularity or
            # the first search hit. Elect one matching building or a cohesive
            # same-child public complex, then reverify its exact address. This
            # does not certify a classroom or the user's actual entrance.
            if (parent_query and result.candidates and len(self.attempts) <= 2
                    and child_category(query) is not None):
                from api.domain.geo_math import distance_m
                self.attempts.append(parent_query)
                parent = self.provider.resolve(parent_query)
                if StationReferenceLookup._trusted(parent):
                    nearby = [c for c in result.candidates if exact_child_identity(c.building, query) is not None
                        and child_parent_matches(c.building, parent_query)
                        and distance_m((c.latitude, c.longitude), (parent.latitude, parent.longitude)) <= 4000]
                    identities = {exact_child_identity(c.building, query) for c in nearby}
                    cohesive = (
                        len(identities) == 1 and None not in identities
                        and all(distance_m((a.latitude, a.longitude), (b.latitude, b.longitude)) <= 600
                                for a, b in combinations(nearby, 2))
                    )
                    if len(nearby) == 1 or (nearby and cohesive):
                        candidate = min(nearby, key=lambda c: (c.building or "", c.address))
                        self.attempts.append(candidate.address)
                        precise = self.provider.resolve(candidate.address)
                        if (StationReferenceLookup._trusted(precise)
                                and place_key(precise.standardized_address or "") == place_key(candidate.address)
                                and any(exact_child_identity(c.building, query) == exact_child_identity(candidate.building, query)
                                        and child_parent_matches(c.building, parent_query)
                                        for c in precise.candidates)
                                and distance_m((precise.latitude, precise.longitude), (parent.latitude, parent.longitude)) <= 4000):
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
            self.attempts.append(candidate.address)
            precise = self.provider.resolve(candidate.address)
            if (StationReferenceLookup._trusted(precise)
                    and place_key(precise.standardized_address or "") == place_key(candidate.address)
                    and self.context_matches(precise, query, parent_query)):
                return precise.model_copy(update={"query_text": raw})
        if last_error is not None and last is None:
            raise last_error
        if relation:
            return AddressResolution(query_text=raw, precision='unresolved', ambiguous=False)
        # A rejected contextual child must not escape as a trusted result.
        if last and not StationReferenceLookup._trusted(last):
            return last.model_copy(update={"query_text": raw})
        return AddressResolution(query_text=raw, precision="unresolved", ambiguous=False)

    def _resolve_named_building(self, name):
        """Require exact named-building proof and an exact address roundtrip."""
        self.attempts.append(name)
        result = self.provider.resolve(name)
        candidates = result.candidates
        if candidates and all(place_key(c.building or '') == place_key(name) for c in candidates):
            from api.domain.geo_math import distance_m
            if all(distance_m((c.latitude, c.longitude),
                    (candidates[0].latitude, candidates[0].longitude)) <= 600 for c in candidates):
                candidate = min(candidates, key=lambda c: c.address)
                self.attempts.append(candidate.address)
                precise = self.provider.resolve(candidate.address)
                if (StationReferenceLookup._trusted(precise)
                        and place_key(precise.standardized_address or '') == place_key(candidate.address)
                        and len(precise.candidates) == 1
                        and place_key(precise.candidates[0].building or '') == place_key(name)
                        and (precise.latitude, precise.longitude) == (candidate.latitude, candidate.longitude)):
                    return precise
        return AddressResolution(query_text=name, precision='unresolved',
            ambiguous=bool(candidates), candidates=candidates,
            provider=result.provider, provider_version=result.provider_version)

    def context_matches(self, result, child_query, parent_query):
        if parent_query is None:
            return True
        if not any(
            (exact_child_identity(c.building, child_query) is not None
             if child_category(child_query) else child_name_matches(c.building, child_query))
            and child_parent_matches(c.building, parent_query)
            for c in result.candidates
        ):
            return False
        if len(self.attempts) >= 4:
            return False
        self.attempts.append(parent_query)
        parent = self.provider.resolve(parent_query)
        if not StationReferenceLookup._trusted(parent):
            return False
        from api.domain.geo_math import distance_m
        return distance_m((result.latitude, result.longitude), (parent.latitude, parent.longitude)) <= 4000


def reference_key(user_id, task_id, raw):
    # Public reference observations are still private to this owner/task. No
    # provider token or arbitrary model coordinate is accepted by this cache.
    return sha256(f"dynamic-place-v1:{user_id}:{task_id}:{normalize_institution_connector(raw)}".encode()).hexdigest()


class OwnedPlaceLookup:
    """Read only trusted task observations; caller still fences revisions."""
    def __init__(self, session, *, user_id, task_id, provider):
        self.session, self.user_id, self.task_id, self.provider = session, user_id, task_id, provider
        self.reference_expires_at = None

    def resolve(self, raw):
        from sqlalchemy import inspect

        from api.persistence.models import OwnedProviderResult
        from api.services.commutes import CommuteService
        if self.session is None or not self.user_id or not self.task_id:
            return self.provider.resolve(raw)
        self.reference_expires_at = None
        now = datetime.now(UTC)
        service = CommuteService(self.session)
        task = service._owned_task(self.user_id, self.task_id)
        if task.status != "active":
            raise ValueError("PLACE.ACTIVE_TASK_REQUIRED")
        current = service.current_destinations(user_id=self.user_id, task_id=self.task_id)
        for row in sorted(current, key=lambda r: (not r.confirmed_by_user, -r.revision)):
            if not same_reference_intent(row.raw_text, raw) or row.expires_at <= now:
                continue
            result = AddressResolution(query_text=raw, standardized_address=row.standardized_address,
                postal_code=row.postal_code, latitude=row.latitude, longitude=row.longitude,
                precision=row.precision, ambiguous=row.ambiguous, candidates=row.candidates or [],
                provider=row.provider, provider_version=row.provider_version)
            if StationReferenceLookup._trusted(result):
                self.reference_expires_at = row.expires_at
                return result
        row = (self.session.get(OwnedProviderResult, reference_key(self.user_id, self.task_id, raw))
               if inspect(self.session.connection()).has_table("owned_provider_results") else None)
        if row and row.owner_user_id == self.user_id and row.kind == "task-place:common-elastic-v2" and row.expires_at and row.expires_at > now and row.payload:
            try:
                result = AddressResolution.model_validate(row.payload)
            except ValueError:
                result = None
            if result is not None and same_reference_intent(result.query_text, raw) and StationReferenceLookup._trusted(result):
                self.reference_expires_at = row.expires_at
                return result.model_copy(update={"query_text": raw})
        return self.provider.resolve(raw)


def record_place(session, *, user_id, task_id, revision, raw, resolution, source_expires_at=None):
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
    if source_expires_at is not None and source_expires_at <= now:
        return None
    # Do not extend freshness on repeated reads or projections of another cache.
    existing = session.get(OwnedProviderResult, key)
    expires = min(now+timedelta(days=1), source_expires_at) if source_expires_at is not None else now+timedelta(days=1)
    if existing and existing.expires_at and existing.expires_at > now:
        expires = min(expires, existing.expires_at)
        try:
            previous = AddressResolution.model_validate(existing.payload)
        except ValueError:
            previous = None
        if previous is not None and same_reference_intent(previous.query_text, raw) and StationReferenceLookup._trusted(previous):
            if expires < existing.expires_at:
                existing.expires_at = expires
                session.flush()
            return key
    statement = insert(OwnedProviderResult).values(cache_key=key,owner_user_id=user_id,
        kind="task-place:common-elastic-v2",payload=resolution.model_dump(mode="json"),
        expires_at=expires)
    session.execute(statement.on_conflict_do_update(index_elements=[OwnedProviderResult.cache_key],
        set_={"payload":statement.excluded.payload,"expires_at":statement.excluded.expires_at},
        where=OwnedProviderResult.owner_user_id==user_id))
    session.flush()
    return key
