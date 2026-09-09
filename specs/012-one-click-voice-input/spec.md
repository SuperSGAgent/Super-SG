# SPEC-012 Product Contract

# Objective

Allow a user to speak a rental request directly to Super from the concierge input. One click starts recording; a second click stops recording, transcribes the captured speech, and automatically submits the transcript through the existing intent-routing flow.

# Scope

- Add a microphone control to the Super concierge and every downstream chat input.
- Capture microphone audio in supported browsers with visible recording state and elapsed time.
- Stop recording on the second click or at a bounded maximum duration.
- Send the completed recording to an authenticated backend transcription endpoint.
- Transcribe through a backend-only speech provider configuration.
- Automatically pass a non-empty transcript to the existing Super intent router.
- Preserve the existing typed-input path and downstream find-home/list-property flows.
- Add bounded backend and frontend contract tests.

# Invariants

## INV-001 One-click recording lifecycle

The first microphone click starts capture and the second stops it. Stopping initiates transcription and submission without an intermediate confirmation step.

## INV-002 Existing routing truth

Speech transcription produces text only. The existing Super intent endpoint remains the sole intent-routing path for both typed and spoken requests.

## INV-003 Backend-only credentials

Speech provider credentials never reach the browser or a `NEXT_PUBLIC_` variable.

## INV-004 Bounded input

The backend accepts only allowlisted audio media types within the configured byte limit. The browser enforces a maximum recording duration.

## INV-005 No empty submission

Empty or whitespace-only transcripts are not submitted to Super and produce an actionable retry message.

## INV-006 Honest state

Permission denial, unsupported recording, transcription progress, provider failure, and cancellation are represented honestly in the UI.

## INV-007 Ephemeral audio

The application does not persist the captured audio. It is held only long enough to transcribe the request.

## INV-008 Compatibility

Typed input and all behavior governed by SPEC-001 through SPEC-011 remain unchanged.

## INV-009 Persistent availability

The microphone remains available after intent routing, including every turn of the find-home and list-property conversations.

# Scenarios

## SCN-001 Voice routes to finding a home

The user records “I need a room near NUS for 1500 dollars from October,” stops recording, and Super automatically enters the find-home flow with that transcript as the opening message.

## SCN-002 Voice routes to listing a property

The user records a property-listing request and Super automatically enters the list-property flow.

## SCN-003 Permission denied

When microphone permission is denied, recording does not start and the user sees an actionable permission message while typed input remains available.

## SCN-004 Empty speech

When the provider returns no speech, no intent request is sent and the user is invited to record again.

## SCN-005 Provider failure

A transcription provider failure produces a bounded error and leaves the existing input usable.

## SCN-006 Maximum duration

Recording stops automatically at the configured maximum duration and proceeds through transcription and submission.

## SCN-007 Repeated conversation input

After the opening voice request is routed, the user can record and automatically submit each subsequent answer by voice in either downstream conversation.

# Out of Scope

- Live partial captions while the user is still speaking.
- Speech synthesis or spoken Super responses.
- Persistent audio storage or playback history.
- Speaker identification, sentiment detection, or biometric processing.
- WebSocket or realtime-session infrastructure.
