# SPEC-014 Product Contract

# Objective

Provide an administrator-only web listing acquisition subsystem for Super that can collect rental advertisements from approved websites into an isolated staging area, preserve source evidence and media, support deterministic review, and promote only explicitly approved records through the existing normalization and listing-intake path. The first adapter targets `www.shichengzufang.com`; the architecture must admit later site adapters and browser or mobile executors without changing the core listing model.

# Scope

- Add an administrator-only visual acquisition workspace without changing the renter-facing conversation, search, or listing-browse experience.
- Add source configuration, one-shot manual jobs, append-only job events, checkpoints, retries, pause/resume/cancel controls, and observable progress.
- Run acquisition in a separate local Python worker that claims PostgreSQL jobs safely and can later be replicated without changing application contracts.
- Define a site-adapter contract with allowlisted domains, configuration validation, listing discovery, detail extraction, stable external identity, and parser versioning.
- Provide HTTP and browser executor abstractions. The Shichengzufang adapter uses HTTP-rendered HTML in this SPEC; browser execution is a bounded extension point, not a required live adapter path.
- Implement the initial Shichengzufang discovery/detail adapter with administrator-bounded start URL, item/page limits, and request interval.
- Persist acquisition items and immutable revisions separately from the existing core listing tables.
- Immediately copy discovered listing images into a private Supabase Storage staging bucket and store their hashes, provenance, ordering, size, MIME type, and status in PostgreSQL.
- Deterministically extract source fields and optionally enrich only non-structured description fields through the existing backend-only AI provider abstraction, retaining confidence and evidence.
- Detect source-local duplicates and compare new revisions with previously approved core listings.
- Provide administrator review of individual records and bounded bulk approve/reject commands.
- On approval only, promote data through existing normalization/intake and media persistence services using one transaction per reviewed item.
- Isolate extracted contact details from public listing/search/conversation responses.
- Add migrations, typed backend interfaces, administrator frontend/API integration, and deterministic backend/frontend/PostgreSQL tests.

# Invariants

## INV-001 Staging isolation

Acquisition and parsing never write directly to `properties`, `units`, `listings`, `listing_observations`, or `listing_media`. A core write occurs only from an authenticated review approval command and reuses the existing normalization/intake and media services.

## INV-002 Ordinary-user separation

Acquisition configuration, jobs, raw evidence, contacts, errors, and review state are available only to administrator routes. Existing renter-facing conversation, search, and browse paths neither expose nor initiate acquisition.

## INV-003 Split administrator authority

JWT permission `listing:acquire` controls source configuration, job execution, staging inspection, and operational controls. JWT permission `listing:review` independently controls approval, rejection, and core promotion. One principal may hold both permissions.

## INV-004 Reproducible bounded jobs

Every job is manually created, one-shot, and bound to an immutable source-configuration snapshot, adapter/parser version, allowed domain, start URL, item/page limits, request interval, and executor mode. Arbitrary URL fetching, schedules, and unbounded traversal are prohibited.

## INV-005 Durable job ownership

The worker claims jobs through PostgreSQL concurrency control, records a lease/heartbeat and append-only events, checkpoints completed work, and safely resumes abandoned or retryable jobs without duplicating accepted revisions.

## INV-006 Adapter and executor separation

Site-specific URL validation, discovery, extraction, and identity logic live behind a typed adapter contract. Transport lives behind typed HTTP and browser executor contracts. Adding another approved adapter or future iOS executor does not modify acquisition job, revision, review, or promotion semantics.

## INV-007 Evidence fidelity

Each revision retains source URL, observed time, raw evidence hash and location, deterministic parser output, parser version, AI output if any, and material field diff. Parsed or AI-derived values never replace or mutate raw evidence.

## INV-008 Deterministic-first interpretation

Required identity and core page fields are extracted deterministically. AI may supplement only allowlisted non-structured fields, must emit confidence and evidence, and cannot conceal a required-selector failure, invent required identity, approve a record, or write to the core model.

## INV-009 Scalable media persistence

Image bytes are copied during acquisition to a private Supabase Storage staging bucket, not PostgreSQL. PostgreSQL stores provenance and object metadata. Approval promotes approved media to the existing media model; rejected or orphaned staging media remains governed by an explicit retention state.

## INV-010 Review atomicity and audit

Each item has an independent `pending_review`, `approved`, `rejected`, or `import_failed` outcome with reviewer, timestamp, reason, and promotion result. Bulk review is a bounded repetition of item-level commands; failure of one item cannot roll back successful sibling decisions.

## INV-011 Revision and disappearance safety

First-seen listings and material business-field changes require review. Technical metadata may update automatically. A listing missing from one run remains unchanged; only two consecutive comparable runs that omit it may create a `suspected_unavailable` review item, and no disappearance automatically changes core status.

## INV-012 Contact isolation

Phone numbers, names, WhatsApp, WeChat, and similar contact data are retained only in restricted raw evidence and a separately authorized contact record. They do not enter public descriptions, search indexes, renter-facing API responses, or AI conversation context.

## INV-013 Existing-domain compatibility

SPEC-001 through SPEC-012 behavior and completed public APIs remain compatible. PostgreSQL remains the source of truth, Alembic remains the application-schema migration authority, and no Redis, Celery, Kafka, or second application database is introduced.

## INV-014 Operational fail-closed behavior

Authentication loss, verification challenges, 403/429 responses, adapter drift, required-field failure, storage failure, expired lease, or repeated transport failure produces an explicit paused/retryable/failed state. The system does not bypass verification, disguise a client, or silently publish partial data.

# Scenarios

## SCN-001 Administrator runs Shichengzufang acquisition

An administrator with `listing:acquire` selects the enabled Shichengzufang source, supplies bounded run parameters, starts a one-shot job, and sees progress as the local worker discovers listing and detail pages.

## SCN-002 Complete staging record

A discovered listing produces a stable source identity, immutable raw revision, deterministic structured fields, restricted contact data, and downloaded staging images without creating a core Listing.

## SCN-003 Administrator approves a new listing

An administrator with `listing:review` reviews source evidence, extracted fields, images, and duplicate hints, approves the item, and the system invokes existing normalization/intake and media persistence to create the corresponding core records atomically.

## SCN-004 Administrator rejects a listing

Rejection records actor, time, and reason, leaves core tables unchanged, and retains staging provenance according to retention state.

## SCN-005 Bounded bulk review

The administrator selects multiple pending records and approves or rejects them. Each item receives an independent auditable result; one import failure is reported without reversing successful siblings.

## SCN-006 Duplicate discovery in the same or later run

The same source listing is encountered again. Stable source identity prevents a duplicate acquisition item, while changed evidence creates a new immutable revision and unchanged evidence is recorded without duplicate core creation.

## SCN-007 Material listing change

A previously approved listing changes price, availability, address, room type, or another configured business field. The administrator sees a field-level diff and core data remains unchanged until review approval.

## SCN-008 Suspected disappearance

A previously observed listing is absent from two consecutive comparable completed runs. The system creates a suspected-unavailable review item but does not automatically mark the core listing unavailable.

## SCN-009 Worker interruption and resume

The worker exits after checkpointing part of a job. After lease expiry, a restarted worker reclaims and resumes the job without duplicating accepted revisions or media objects.

## SCN-010 Adapter drift or transport throttling

A required selector disappears or the source returns a verification, 403, or 429 response. The job enters an honest actionable state with evidence and does not guess fields, loop indefinitely, or promote content.

## SCN-011 Authorization boundaries

A normal renter or a principal holding only one administrator permission cannot access the other permission's API operations, staging evidence, contacts, or review actions.

## SCN-012 User-visible compatibility

After an approved listing is promoted, existing Super search, browse, shortlist, and conversation flows can consume it through existing core interfaces; pending and rejected acquisition records remain invisible.

# Out of Scope

- Scheduled or recurring acquisition.
- iPhone, Android, Appium, XCUITest, or mobile-device execution.
- A production PropertyGuru, Facebook, Xiaohongshu, or other second-site adapter.
- Captcha bypass, signature cracking, device-fingerprint spoofing, proxy rotation, anti-detection, or ban evasion.
- Automatic approval, automatic core publication, or automatic status changes based only on source disappearance.
- Automated contact, messaging, negotiation, viewing booking, or payment.
- Public exposure of source contacts or acquisition evidence.
- Distributed queues or new infrastructure such as Redis, Celery, Kafka, Elasticsearch, or a second database.
- A general-purpose arbitrary URL crawler, administrator-authored executable selectors, or runtime code injection.
- A complete retention/purge scheduler; this SPEC records retention state and permits explicit administrator cleanup only.
