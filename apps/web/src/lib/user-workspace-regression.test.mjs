import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("home exposes both completed user journeys", () => {
  const home = read("../app/page.tsx");
  assert.match(home, /href: "\/rentals"/);
  assert.match(home, /href: "\/rentals\/browse"/);
  assert.match(home, /href: "\/rentals\/list-property"/);
  assert.doesNotMatch(home, /demo-only|Coming later|Foundation preview/);
});

test("rental browsing and matching remain connected to backend search", () => {
  const intake = read("../components/rental-intake.tsx");
  const search = read("search-api.ts");
  assert.match(intake, /runSearch\(searchConstraints/);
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
