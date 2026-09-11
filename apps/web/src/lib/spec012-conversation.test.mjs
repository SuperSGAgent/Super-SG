import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const root = dirname(fileURLToPath(import.meta.url));
const component = readFileSync(join(root, "../components/listing-conversation.tsx"), "utf8");
const client = readFileSync(join(root, "listing-conversation-api.ts"), "utf8");

test("SPEC-012 chat UI sends an authenticated multi-turn draft", () => {
  assert.match(client, /Authorization: `Bearer \$\{API_TOKEN\}`/);
  assert.match(client, /conversation_id: conversationId/);
  assert.match(client, /message, draft/);
  assert.match(component, /setDraft\(next\.draft\)/);
  assert.match(component, /globalThis\.crypto\.randomUUID/);
});

test("SPEC-012 chat UI exposes follow-up, confirmation, save, and error states", () => {
  assert.match(component, /response\?\.question/);
  assert.match(component, /response\?\.action === "CONFIRMATION"/);
  assert.match(component, /response\?\.action === "SAVED"/);
  assert.match(component, /response\?\.action === "VALIDATION_ERROR"/);
  assert.match(component, /role="alert"/);
  assert.match(component, /role="status"/);
});
