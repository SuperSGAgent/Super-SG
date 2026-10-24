# SPEC079 implementation boundaries

## Shared execution, domain-owned meaning

`api/platform/` owns capability registration, typed tool authorization, bounded
model orchestration, durable leases, idempotency, events and failure terminals.
It imports no rental/marketplace domain models or concrete persistence models.
The persistence model bundle, revision accessor, tool registry and concurrent-read
exception are injected by an adapter. Existing SQL workflow table/column names
remain a storage compatibility ABI; they do not make buyer/travel state rental
preferences.

`modules/rental.py` retains the existing rental planner, screening, provenance,
state commit and recommendation policy. The existing rental API delegates through
its registration and uses the shared durable executor. `modules/journey.py` and
`modules/secondhand.py` use the common bounded model loop and independently typed
state/tool/answer contracts. A module does not inherit another module's tools.
No framework replacement, multi-agent subsystem or second write authority exists.

## Owned state and conversation

`find_home` retains its existing preference/history schema. Independent `journey`
and `secondhand` tasks use `capability_task_states` and `capability_turns`, keyed
through the owned task. UI-writable task state cannot overwrite these rows.
State revisions, current source versions and leases are checked before/after
reads and at final commit. Valid final answers commit staged domain state and
history atomically. Failed turns retain the failed dialogue report but never
commit staged business changes; following turns can still see the literal request.
Replay returns the same owned response without another model/provider call.

The common conversation API chooses a registered module from the owned task type,
not an untrusted client tool name. A new business adds typed state/tools and an
adapter, one composition-root registration, intentional schema/API task-type
changes, and a user entry. It must be explicitly admitted by release policy.
It cannot silently inherit personal credentials, all modules or administrator
permissions. A future public catalog requires a separate publication/visibility
policy; the current secondhand catalog is private to its importing account.

## Human answers and evidence

The independent journey wire writes each sentence once as a typed segment:
ordinary text, aggregate duration, actual route option or walking duration.
The server derives exact citation spans and measured metadata from its observed
provider result. Existing numeric/line/transfer/source/expiry/context validators
still run; ungrounded prose and changed source IDs are rejected. This removes
model duplication of reply text into multiple attribution fields, not validation.

Institution reference identities are source-linked and separate from coarse
rental recall hints. Specific campuses/buildings take precedence over a default.
The rail-name snapshot has data.gov.sg provenance/licence/hash and explicitly
retains its 2017 coverage age. It is not a current operating-network inventory.
Explicit station names can still reach provider resolution. Public references
never become property coordinates, current vacancy or certified doorstep travel.

Secondhand tools read a separate PostgreSQL catalog and preserve source pricing
basis, advertised quantity and seller-reported condition. SQL paging/counts are
bounded and account-scoped. Whole-bundle prices cannot become per-item prices.
Read-only hypothetical price searches are separate from accepted buyer changes.
The server renders observed offer prices; selected product versions/status are
revalidated under lock at commit. Import is an explicit authenticated admin-data
operation, not an agent tool or public publication.

## Rollback and release

Migrations0050/0051 reject downgrade when new task types, business state/history or
catalog rows would become unreadable/lost. Once new contexts exist, an old0049
application is NOT a safe rollback reader. Keep a compatible SPEC079 application
floor and disable the new capability admission if necessary; never delete user
contexts or blindly restore an older database to make a downgrade succeed.
Preserve the pre-delivery backup for recovery with a separately reviewed data plan.

The installed named-local-owner GPT scope, provider quotas and nondefault staged
release model remain unchanged. Local test qualification is not production
latency/cost admission. Test products exist only in the isolated cloned inventory.
No public scraping, seller contact, purchase, payment or external publication is
implemented or authorized. Browser acceptance is reported separately from internal
service/model/provider tests and filesystem media checks.
