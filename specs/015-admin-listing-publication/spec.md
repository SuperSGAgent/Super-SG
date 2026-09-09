# SPEC-015 Administrator Listing Publication

## Objective

Keep the modular monolith, single Next.js deployment, single FastAPI application, separate acquisition worker, and one PostgreSQL database while making the boundary between acquired evidence, imported core drafts, and renter-visible listings explicit.

## Decisions

- Acquisition is an internal administrator capability. One administrator may create, review, approve, reject, and publish, with actor and timestamp audit fields on consequential transitions.
- The shared identity/session system is used. The UI exposes an administrator-only navigation entry and a visually distinct `/admin/acquisition` workspace; backend authorization remains authoritative.
- Acquisition jobs remain durable and asynchronous. The UI polls the API every 3–5 seconds while work is active; no WebSocket, SSE, or direct worker/UI connection is introduced.
- Approve imports one immutable acquisition revision into the Core model as `draft`. Approval never makes a listing renter-visible.
- Publish is a separate, explicit, confirmed command. Only `published` listings may appear in renter-facing search or browse responses.
- Staging evidence is immutable. Human corrections belong to the Core draft. A later crawl produces a new observation rather than altering old evidence.
- A repeated source identity may automatically refresh source-owned dynamic fields. Manually locked presentation fields are preserved, and a missing source field never means deletion without an explicit source signal.
- One missing complete crawl marks a listing stale but does not unpublish it. An explicit source-unavailable response may archive immediately; otherwise the default threshold is three comparable complete omissions and is source-configurable.
- Staged images remain private and use short-lived signed preview URLs. Approval copies selected images to the canonical `listing-media` bucket; Core rows never reference the staging bucket.

## Invariants

1. `acquisition_revisions`, contacts, raw objects, and decision history remain restricted to administrator APIs.
2. `listings.publication_status` is one of `draft`, `published`, or `archived`; public queries require `published`.
3. Approval and publication record separate actors and timestamps and are idempotent/conflict-safe.
4. Media copy, normalization, Core draft creation, and approval audit form one item-level operation; a failed copy produces `import_failed` and no published listing.
5. The frontend may hide administrator navigation based on session claims, but every acquisition and publication API validates authorization independently.

## Deferred

- Separate admin identity provider, separate frontend deployment, second backend, second database, realtime progress transport, mandatory two-person approval, and automated scheduled crawling.
- Field-level Core draft editing UI and automatic refresh of protected/source-owned fields require a follow-up data-ownership matrix before implementation. `manual_locked_fields` is introduced now as the persistence seam.
