"""Typed current feedback uses the existing owned, revision-fenced writer."""
import re
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from api.domain.listing_feedback import ListingFeedbackRequest
from api.domain.preferences import PreferenceState
from api.domain.rental_followthrough import source_passage_open
from api.domain.rental_user_choices import unquoted_occurrence
from api.persistence.models import ListingFeedbackEvent, RentalRecommendationSnapshot
from api.services.conversation_context import displayed_historical_rows
from api.services.listing_feedback import (
    FeedbackConflictError,
    FeedbackNotFoundError,
    ListingFeedbackService,
)


class ChatListingFeedback(BaseModel):
    model_config = ConfigDict(extra='forbid')
    listing_id: UUID
    quote: str = Field(min_length=1, max_length=280,
        description='Exact current explicit rejection of ONE owned displayed listing, including its reason. No area-wide inference, quotes or hypothetical examples.')


def apply_chat_feedback(session, tools, proposal):
    if proposal is None:
        return None
    message = tools.message
    quote = proposal.quote
    start = message.find(quote)
    if (start < 0 or message.count(quote) != 1
            or not current_rejection(message, start, start + len(quote))
            or proposal.listing_id not in tools.historical_listing_ids):
        raise ValueError('FEEDBACK.CURRENT_OWNED_REJECTION_REQUIRED')
    request_id = uuid5(NAMESPACE_URL, f'rental-chat-feedback:{tools.task_id}:{tools.message_id}')
    previous = session.scalar(select(ListingFeedbackEvent).where(
        ListingFeedbackEvent.task_id == tools.task_id, ListingFeedbackEvent.client_request_id == request_id))
    if previous is not None:
        if (previous.actor_user_id != str(tools.user_id) or previous.listing_id != proposal.listing_id
                or previous.reason != quote or previous.action != 'reject'):
            raise ValueError('FEEDBACK.MESSAGE_ALREADY_BOUND')
        return {'listing_id': str(proposal.listing_id), 'quote': quote,
            'feedback_revision': previous.feedback_revision, 'replayed': True}
    source = next((r for r in feedback_reference_candidates(session, tools)
        if r['listing_id'] == str(proposal.listing_id)), None)
    if source is None:
        raise ValueError('FEEDBACK.DISCLOSED_SOURCE_REQUIRED')
    request = ListingFeedbackRequest(
        client_request_id=request_id,
        listing_id=proposal.listing_id, action='reject', reason=quote,
        source_snapshot_id=UUID(source['snapshot_id']),
        expected_preference_revision=tools.state.revision,
        expected_feedback_revision=tools.state.consultation.listing_feedback.revision)
    service = ListingFeedbackService(session)
    try:
        result = service.apply(str(tools.user_id), tools.task_id, request, historical_rejection=True)
    except (FeedbackConflictError, FeedbackNotFoundError) as exc:
        raise ValueError('FEEDBACK.OWNED_SOURCE_CHANGED') from exc
    task = service._task(str(tools.user_id), tools.task_id)
    feedback = PreferenceState.model_validate(task.preference_state).consultation.listing_feedback
    tools.original = tools.original.model_copy(update={'consultation': tools.original.consultation.model_copy(
        update={'listing_feedback': feedback})})
    tools.state = tools.state.model_copy(update={'consultation': tools.state.consultation.model_copy(
        update={'listing_feedback': feedback})})
    return {'listing_id': str(proposal.listing_id), 'quote': quote,
        'feedback_revision': result.feedback_revision, 'authority': 'current_owned_listing_rejection'}


def current_rejection(message, start, end):
    if not unquoted_occurrence(message, start, end) or source_passage_open(message, start):
        return False
    # Guard the full sentence's provenance, without treating an area-ban denial
    # as retraction of the listing rejection (the actual failed scenario).
    left = max(message.rfind(mark, 0, start) for mark in '。！？!?\n') + 1
    tail = re.search(r'[。！？!?\n]', message[end:])
    right = end + tail.start() if tail else len(message)
    sentence = message[left:right]
    if re.search(r'如果|假设|例如|比如|是否|为什么|为何|什么原因|[?？]|不是说|并不是说|(?:他|她|朋友|屋主|房东)(?:说|写|表示)|\b(?:if|suppose|example|whether|said|why)\b', sentence, re.IGNORECASE):
        return False
    return possible_rejection(message[start:end])


def possible_rejection(message):
    if re.search(r'为什么|为何|什么原因|\bwhy\b', message, re.IGNORECASE):
        return False
    return bool(re.search(r'不考虑|不喜欢|不想要|不要(?:再|重复)?推荐|不再推荐|排除|拒绝|\b(?:reject|exclude|do not recommend|don.t recommend)\b', message, re.IGNORECASE))


def feedback_reference_candidates(session, tools):
    """Historical labels/prices help resolve references, never current facts."""
    seen, rows = set(), []
    for stored in session.scalars(select(RentalRecommendationSnapshot).where(
            RentalRecommendationSnapshot.task_id == tools.task_id)
            .order_by(RentalRecommendationSnapshot.created_at.desc()).limit(32)):
        payload = stored.response_payload
        if payload.get('binding', {}).get('owner_scope') != str(tools.user_id):
            continue
        for row in displayed_historical_rows({'recommendation': payload}):
            key = row['listing_id']
            if UUID(key) not in tools.historical_listing_ids or key in seen:
                continue
            seen.add(key)
            rows.append({'listing_id': key, 'snapshot_id': str(stored.id),
                'title': row.get('title'), 'address': row.get('address'),
                'previously_shown_rent': row.get('monthly_rent_sgd'),
                'source_excerpt': feedback_offer_excerpt(row)})
            if len(rows) == 4:
                return rows
    return rows


def feedback_offer_excerpt(row):
    text = row.get('description') or ''
    amount = str(row.get('monthly_rent_sgd') or '').removesuffix('.00')
    index = text.find(amount) if amount else -1
    return text[max(0, index-35):max(0, index-35)+120]
