# SPEC101 — Evidence-driven refinement and task feedback

Authorized by the user's request to implement multi-round matching, soft-only
fallback and feedback learning. Extend the existing modular monolith, not its
architecture. PostgreSQL remains authoritative.

Every round recomputes from current accepted needs and source evidence. Rank
restriction questions by the number of candidates that an answer can immediately
resolve, then affected candidates; sensitive identity questions lose ties to
ordinary lifestyle questions. No fixed two-question limit. Source uncertainty
must never be answered by the renter. Declined and delivered questions retain
existing durable suppression and goal continuation. Source restriction questions
with canonical preference targets (cooking, co-residence, pets, occupants, visitors)
use the same owned delivered-question checkpoint as amenity refinement; only a
validated current answer to that target resumes work. Pause and replay still fence it.

Feedback is task-scoped, explicit and reversible. Extend existing reject/restore
controls with like/unlike, retaining snapshot ownership, revision fencing,
idempotency and append-only audit. Likes are tie-breakers after eligibility,
explicit preference satisfaction and locality, never evidence that a home fits.
A rejection clears a prior like. An explicit like of a newly disclosed current
candidate can replace rejection. Cold task state includes bounded latest reasons;
model context labels them historical, listing-specific user reports, not property
facts or new requirements. A reason can motivate clarification but cannot silently
change a value/strength, reject a whole area, or update account memory. Existing
current-message typed preference writer handles explicitly revised requirements.

When comparing soft compromises, prefer fewer/high-importance misses before
lower-priority misses, retaining original preference values. Fully meeting known
requirements precedes soft alternatives. Missing evidence is not a soft miss or
permission to relax hard constraints. Disclose actual compromises using existing
criterion evidence. Remove automatic percentage-budget/bedroom relaxation
suggestions: these hard limits remain until the user explicitly changes them.
No claim that scoped inventory is the whole market.

Acceptance: more than two consequential questions can advance without repeats;
source-only/sensitive/declined boundaries remain; exact feedback survives reload,
replay and reversal; likes never promote hard failures or unknown evidence;
reasons reach subsequent model context but never the preference writer as new
user authority; soft ranking favors the smallest evidenced compromise without
changing preferences. Run database tests, ranking and conversation regressions,
frontend lint/build. Record real-provider limitations separately from fixture tests.

This is online task-state learning, not model-weight training. No cross-task
learning without separate explicit memory consent. No external communications.
