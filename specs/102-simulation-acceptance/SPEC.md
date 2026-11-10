# SPEC102 — Close real rental simulation failures

Extends SPEC101 under the user's instruction to fix failed acceptance scenarios.
No architecture, schema or external communication changes.

1. Personal rental assessment must reject explicitly commercial offers and reject
bed/shared-room offers for a whole-unit request, even when normalization labels
these whole units. Raw offered object takes precedence over normalized defaults.
Property amenities and nearby businesses are not offered objects. Object ambiguity
cannot establish a party monthly price. Apply this in the shared assessment before
preview, ranking and route admission; invalidate prior assessment identities.
2. Explicit current-message listing feedback must use the existing owned feedback
writer and audit, not conversational promises. A typed proposal must bind an exact
current quote and one previously disclosed owned listing. No inferred area ban or
preference changes. Ambiguous references require clarification. Feedback must be
applied before subsequent discovery and survive reload/replay.
3. A closed answer or refusal to an immediately preceding owned eligibility
question may continue its retained matching goal. Refusal supplies no eligibility
fact, suppresses that question, never clears a pause, and cannot manufacture a
new goal. Preserve task/epoch/message and completed-question provenance.

Acceptance: rerun the original family, SMU multi-round/rejection/refusal, and
feedback replay/reversal scenarios with actual providers. No stall/bedspace in
family candidates; all hard requirements unchanged on soft relaxation; rejected
listing absent from subsequent personal search; refusal advances the owned task
without repeated identity questions. Source gaps are honestly reported, never
called a match. Record remaining failures separately from test successes.

Implementation refinements from actual replays: preserve offered-object evidence
through the private parser projection and include its parser dependency in the
cache fingerprint. Resolve feedback references using bounded historical displayed
address, price and offer excerpt, because a portal title may name a different room
in the same advertisement. A historical rejection may use an owned previously
shown snapshot even after a later question/expiry; it is not a current availability
claim. Existing positive feedback keeps current-snapshot checks. Repeated proposals
within the same chat message must not create another feedback event. Why/quoted/
hypothetical feedback statements are not new rejection authority. Expose the
feedback proposal/context only when applicable to keep ordinary turns within the
existing model-input budget.

An adjacent demographic apposition can bind its original owned explicit household
total (e.g. 我们一家三口，两名成人一个孩子) when quantities agree. Preserve the complete
verbatim evidence span; unrelated, hypothetical or conflicting counts cannot lend
ownership. This does not infer new family identities or relax any requirement.
