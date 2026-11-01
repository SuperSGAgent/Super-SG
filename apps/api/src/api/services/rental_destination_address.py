"""Current owned campus refinement -> explicit address reference, not a need rewrite.

The writer remains the authority for the school/campus. This narrow relation
requires its accepted current refinement followed immediately by an affirmative
address assertion. Notes and proposed search aliases supply no address authority.
"""
import re
from dataclasses import asdict, dataclass

from api.domain.preferences import PreferenceField as F
from api.domain.rental_user_choices import owned_assertion_scope
from api.domain.renter_actor import _uncertain_current_assertion
from api.domain.requirement_semantics import assertion_sentence_span
from api.enrichment.domain import AddressResolution

DESTINATIONS = {F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT}
_ADDRESS = re.compile(r'[\s，,：:]*地址(?:是|为)\s*(?P<address>'
    r'[0-9]{1,5}[A-Za-z]?\s+[A-Za-z][A-Za-z0-9 .\'-]{2,140}?[，,\s]*'
    r'(?:邮编|postal(?:\s+code)?|Singapore)\s*[0-9]{6})(?![0-9])', re.IGNORECASE)


@dataclass(frozen=True)
class CurrentDestinationAddress:
    schema: str
    owner_id: str
    task_id: str
    message_id: str
    epoch: int
    canonical: str
    institution: str
    address: str
    campus_quote: str
    campus_span: tuple[int, int]
    address_span: tuple[int, int]

    def payload(self):
        return asdict(self)


def current_destination_address(tools, query):
    """Prove the relation from the accepted writer plus complete current report."""
    state = tools.task_state
    if (tools.task_protocol != 'rental-task-context-v2' or state is None
            or state.owner_id != str(tools.user_id) or state.task_id != str(tools.task_id)
            or state.message_id != tools.message_id or state.epoch != tools.context_epoch_start_turn
            or tools.context_reset or state.search_paused):
        return None
    if not any(n.tool == 'preferences.propose' and n.status == 'succeeded' for n in state.nodes):
        return None
    values = tuple(v for v in tools.state.values if v.field in DESTINATIONS)
    prior = tuple(v for v in tools.original.values if v.field in DESTINATIONS)
    if len(values) != 1 or len(prior) != 1:
        return None
    value, old = values[0], prior[0]
    if (value.field != F.DESTINATION_SCHOOL or old.field != value.field
            or value.value != query or value.source != 'user_message'
            or value.source_message_id != tools.message_id
            or not isinstance(old.value, str) or not query.startswith(old.value.strip()+' ')):
        return None
    detail = query[len(old.value.strip())+1:]
    if not re.search(r'校区|\bcampus\b', detail, re.IGNORECASE):
        return None
    quote = value.evidence_text
    message = tools.message
    if message.count(quote) != 1 or detail not in quote:
        return None
    start = message.index(quote)
    end = start+len(quote)
    address = _ADDRESS.match(message, end)
    if address is None or len(re.findall(r'(?<![0-9])[0-9]{6}(?![0-9])', message)) != 1:
        return None
    # A directly following address attribution/withdrawal qualifies this
    # reference, not an unrelated older renter assertion or arbitrary note.
    tail = message[address.end():]
    if re.match(r'[\s，,。；;]*'
            r'(?:以上|上述|这|那)(?:个|些)?(?:地址|校区|情况)?(?:只|仅|并)?'
            r'(?:(?:是|来自|属于)(?:我(?:的)?)?(?:朋友|同事|亲戚|他|她)(?:的)?(?:地址|校区|情况)'
            r'|(?:不是|并非|不属于)(?:我|我们|本人|当前|现在)'
            r'|(?:是|属于)(?:我(?:的)?)?(?:旧地址|旧校区))', tail):
        return None
    low, high = assertion_sentence_span(message, start, address.end())
    if (not owned_assertion_scope(message, start, address.end())
            or _uncertain_current_assertion(message[low:high])):
        return None
    return CurrentDestinationAddress(schema='rental-current-destination-address-v1',
        owner_id=str(tools.user_id), task_id=str(tools.task_id), message_id=tools.message_id,
        epoch=state.epoch, canonical=query, institution=old.value,
        address=address['address'], campus_quote=quote, campus_span=(start, end),
        address_span=address.span('address'))


def institution_key(value):
    """Structural campus notation only; never a translated institution alias."""
    value = re.sub(r'校区|\bcampus\b', ' ', value, flags=re.IGNORECASE)
    return ' '.join(re.sub(r'[^\w]+', ' ', value.casefold()).split())


class CurrentDestinationAddressLookup:
    def __init__(self, provider, binding, alternatives=(), *, tracker=None):
        self.lookup = provider
        self.binding = binding
        self.attempts = tracker.attempts if tracker is not None else []
        # These model expansions remain non-authoritative; they cannot replace
        # the exact independently bound user address or add a provider retry.
        self.rejected_alternatives = list(alternatives)
        self.identity_scope = None

    def resolve(self, query):
        if query != self.binding.canonical:
            raise ValueError('PLACE.CURRENT_ADDRESS_BINDING_MISMATCH')
        result = self.lookup.resolve(self.binding.address)
        from api.services.location_references import StationReferenceLookup
        if StationReferenceLookup._trusted(result) and len(result.candidates) == 1:
            key = institution_key(result.candidates[0].building or '')
            if key == institution_key(self.binding.canonical):
                self.identity_scope = 'campus_and_address'
            elif key == institution_key(self.binding.institution):
                self.identity_scope = 'institution_and_address'
            if self.identity_scope:
                return result.model_copy(update={'query_text': query})
        return AddressResolution(query_text=query, precision='unresolved',
            ambiguous=bool(result.candidates), candidates=result.candidates,
            provider=result.provider, provider_version=result.provider_version)


def address_reference_disclosure(binding, identity_scope):
    if identity_scope == 'campus_and_address':
        return '本轮用户明确关联的地址、学校及校区名称已由地点服务核对；这是公开参考点，并非已确认的实际入口。'
    return '学校及本轮用户明确关联的地址已由地点服务核对；校区标签来自用户陈述，服务未独立核实该标签。这是公开参考点，并非已确认的实际入口。'


def owned_address_reference_disclosure(session, *, user_id, task_id, query, address):
    """Read the matching owned verified tool proof, not arbitrary stored notes."""
    from datetime import UTC, datetime

    from sqlalchemy import select

    from api.persistence.models import RentalWorkflowRun, RentalWorkflowToolRun
    from api.services.commutes import CommuteService

    CommuteService(session)._owned_task(user_id, task_id)
    rows = session.scalars(select(RentalWorkflowToolRun).where(
        RentalWorkflowToolRun.task_id == task_id,
        RentalWorkflowToolRun.tool_name == 'places.lookup',
        RentalWorkflowToolRun.status == 'succeeded',
        RentalWorkflowToolRun.result['query'].astext == query,
        RentalWorkflowToolRun.result['resolution']['standardized_address'].astext == address,
    ).order_by(RentalWorkflowToolRun.created_at.desc()))
    for row in rows:
        result = row.result or {}
        binding = result.get('reference_binding')
        if not isinstance(binding, dict):
            continue
        run = session.get(RentalWorkflowRun, row.run_id)
        try:
            proof = CurrentDestinationAddress(**{key: binding[key] for key in CurrentDestinationAddress.__dataclass_fields__})
            expiry = datetime.fromisoformat(binding['reference_expires_at'])
        except (KeyError, TypeError, ValueError):
            continue
        if (proof.schema != 'rental-current-destination-address-v1' or proof.owner_id != str(user_id)
                or proof.task_id != str(task_id) or proof.canonical != query
                or binding.get('verified_address') != address or run is None
                or str(run.task_id) != str(task_id) or run.client_message_id != proof.message_id
                or row.parameters.get('query') != query or expiry.tzinfo is None
                or expiry <= datetime.now(UTC) or binding.get('provider_identity_scope') not in {
                    'institution_and_address', 'campus_and_address'}):
            continue
        return address_reference_disclosure(proof, binding['provider_identity_scope'])
    return None
