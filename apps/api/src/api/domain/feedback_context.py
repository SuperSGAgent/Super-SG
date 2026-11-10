"""Read-only, task-scoped feedback. Never supplies property or write authority."""


def feedback_context(state):
    feedback = state.consultation.listing_feedback
    return {
        "revision": feedback.revision,
        "authority": "historical_listing_specific_user_feedback_not_property_facts_or_new_requirements",
        "omitted_notes": max(0, len(feedback.notes) - 4),
        "liked_count": len(feedback.liked_listing_ids),
        "rejected_count": len(feedback.rejected_listing_ids),
        "recent": [{"disposition": n.disposition, "source_title": n.source_title,
                    "reason": n.reason} for n in feedback.notes[-4:]],
    }
