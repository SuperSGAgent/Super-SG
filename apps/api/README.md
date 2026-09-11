## API surface

- `GET /health`
- `POST /api/v1/listings/intake`
- `POST /api/v1/listings/screen`
- `POST /api/v1/listings/search` (requires the `listing:search` permission)
- `POST /api/v1/speech/transcriptions` (raw audio body; requires the `listing:search` permission)

The search endpoint reads active persisted listings, selects the latest observation, and returns normalized listing fields plus deterministic screening results. It does not crawl portals or create listings.

## Local rental inventory

Import the bounded, idempotent PropertyGuru development snapshot:

```bash
./.venv/bin/python scripts/import_propertyguru_snapshot.py
./.venv/bin/python scripts/import_shared_room_snapshot.py
```

The snapshots contain ten whole-unit and ten shared-room public rental listings
captured on 2026-09-03. They are for local functional testing only; availability
and pricing must be verified at the source before use.

## Voice input

Voice transcription defaults to `qwen3-asr-flash` and reuses
`LLM_API_BASE_URL` plus `LLM_API_KEY_ENV`. Set `SPEECH_API_BASE_URL` or
`SPEECH_API_KEY_ENV` only when speech should use a different compatible
provider configuration. Captured audio is transcribed in memory and is not
persisted by the API.

## Administrator-managed LLM profiles

Administrators can configure OpenAI, Grok, OpenAI-compatible, and local
OpenAI-compatible endpoints through `GET/POST/PUT
/api/v1/admin/llm-profiles` and activate one profile at a time. Remote API
keys are never stored in the database: a profile stores only an environment
variable name such as `OPENAI_API_KEY`, `XAI_API_KEY`, or
`DASHSCOPE_API_KEY`. The selected model is used by rental and owner chat;
when no managed profile is active, the existing `LLM_*` environment settings
remain the fallback.
