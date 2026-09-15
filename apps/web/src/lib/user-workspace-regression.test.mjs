import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("Super is the single entry point for finding and listing a home", () => {
  const config = read("../../next.config.ts");
  const shell = read("../components/app-shell.tsx");
  const concierge = read("../components/super-concierge.tsx");
  assert.match(config, /"\/rentals\/list-property"/);
  assert.match(config, /destination: "\/rentals"/);
  assert.match(concierge, /find_home/);
  assert.match(concierge, /list_property/);
  assert.doesNotMatch(shell, /label: "List a property"/);
  assert.doesNotMatch(shell, /label: "Settings"/);
});

test("rental browsing and matching remain connected to backend search", () => {
  const intake = read("../components/rental-intake.tsx");
  const search = read("search-api.ts");
  assert.match(intake, /searchSessionFromRecommendation/);
  assert.match(intake, /getRentalChatReply/);
  assert.match(search, /\/api\/v1\/listings\/search/);
  assert.match(search, /\/api\/v1\/rental-chat/);
});

test("acquisition console is separated from primary user navigation", () => {
  const shell = read("../components/app-shell.tsx");
  assert.match(shell, /pathname\.startsWith\("\/admin"\)/);
  assert.match(shell, /Super Agent Admin/);
  assert.match(shell, /Return to user workspace/);
  assert.match(shell, /Administrator/);
});
