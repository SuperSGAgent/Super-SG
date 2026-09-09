import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../../../..", import.meta.url).pathname;
const concierge = readFileSync(join(root, "apps/web/src/components/super-concierge.tsx"), "utf8");
const recorder = readFileSync(join(root, "apps/web/src/components/voice-input-button.tsx"), "utf8");
const rental = readFileSync(join(root, "apps/web/src/components/rental-intake.tsx"), "utf8");
const owner = readFileSync(join(root, "apps/web/src/components/owner-listing-intake.tsx"), "utf8");
const api = readFileSync(join(root, "apps/web/src/lib/owner-api.ts"), "utf8");

test("voice input uses a click-to-start and click-to-stop MediaRecorder lifecycle", () => {
  assert.match(recorder, /getUserMedia\(\{ audio: true \}\)/);
  assert.match(recorder, /recording \? stop\(\) : void start\(\)/);
  assert.match(recorder, /MAX_RECORDING_SECONDS = 120/);
  assert.match(recorder, /aria-label=\{recording \? "停止录音"/);
});

test("completed speech is transcribed and automatically routed through Super intent", () => {
  assert.match(recorder, /const result = await transcribeSpeech\(blob\)/);
  assert.match(concierge, /await routeMessage\(text\)/);
  assert.match(api, /\/api\/v1\/speech\/transcriptions/);
  assert.match(api, /body: audio/);
});

test("voice input preserves typed entry and releases microphone resources", () => {
  assert.match(recorder, /streamRef\.current\?\.getTracks\(\)\.forEach/);
  assert.match(concierge, /void route\(\)/);
});

test("the reusable microphone remains available in every conversation stage", () => {
  assert.match(concierge, /<VoiceInputButton/);
  assert.match(rental, /<VoiceInputButton/);
  assert.match(owner, /<VoiceInputButton/);
  assert.match(rental, /sendMessage\(undefined, text\)/);
  assert.match(owner, /send\(text\)/);
});
