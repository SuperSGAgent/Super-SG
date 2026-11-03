"""Presentation planning shares the execution deadline, never execution authority."""
from dataclasses import dataclass

from api.services.rental_active_goals import active_goals

FACTUAL_DELIVERY_INSTRUCTIONS = (
    'For mixed factual/housing goals, reply only to the factual question; the server renders housing work. '
    'Explain concepts in words without unsolicited numeric examples or tax rates. '
    'If the user explicitly asks one-month deposit plus first-month rent arithmetic, use one premise and one '
    'correct total: 例如月租<M>新元，押金与首月租金合计<T>新元。 Replace M and T with numbers, T=2*M; '
    'do not repeat component amounts. Explain assumptions, excluded fees and unchanged actual needs separately. '
    'This is hypothetical arithmetic, never an observed offer or permission to edit needs.')


def presentation_observations(observations):
    # The understanding already authored its proposed needs. A verified save
    # receives a deterministic receipt; new external evidence needs authorship.
    return frozenset(key for key, value in observations.items()
        if value.get('tool') != 'preferences.propose')


@dataclass(frozen=True)
class PresentationPlan:
    kinds: frozenset[str]

    @property
    def reserve_seconds(self):
        return 12 if self.kinds & {'factual', 'journey'} else 2

    @property
    def mixed_factual(self):
        return 'factual' in self.kinds and bool(self.kinds - {'factual', 'needs'}) and 'journey' not in self.kinds

    def requires_author(self, *, draft, draft_observations, observations):
        return 'journey' in self.kinds or ('factual' in self.kinds
            and (draft is None or draft_observations != presentation_observations(observations)))


def presentation_plan(tools):
    return PresentationPlan(frozenset(goal.kind for goal in active_goals(tools)))


def factual_observation_view(tools):
    """Only evidence the factual author can cite; housing rendering stays server-side.

    Preserve complete place observations, including failures and ambiguity. This
    is a presentation read view, never a change to persisted tools or authority.
    """
    return {key: value for key, value in tools.observations.items()
        if value.get('tool') == 'places.lookup'}


def validate_factual_component_scope(answer, tools):
    """A response component cannot carry sibling housing or journey authority."""
    if ('factual' not in presentation_plan(tools).kinds or answer.listing_ids
            or answer.travel_references or answer.itinerary_references or answer.route_plans
            or answer.intent not in {'ask', 'advise'}
            or any(tools.sources.get(source, {}).get('tool') not in {'places.lookup', 'preferences.propose'}
                for source in answer.citations)):
        raise ValueError('ANSWER.FACTUAL_COMPONENT_SCOPE_INVALID')
