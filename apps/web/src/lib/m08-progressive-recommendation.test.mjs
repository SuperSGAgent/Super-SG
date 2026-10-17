import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const searchApi = readFileSync(new URL("./search-api.ts", import.meta.url), "utf8");
const intake = readFileSync(new URL("../components/rental-intake.tsx", import.meta.url), "utf8");
const results = readFileSync(new URL("../components/listing-results.tsx", import.meta.url), "utf8");

test("recommendations restore from the revision-bound server endpoint", () => {
  assert.match(searchApi, /recommendations\/current\?task_id=/);
  assert.match(searchApi, /response\.status === 204/);
  assert.match(intake, /getCurrentRecommendation\(remote\.id\)/);
  assert.match(intake, /searchSessionFromRecommendation/);
});

test("sending a rapid follow-up does not clear the visible candidate snapshot", () => {
  const sendBody = intake.slice(intake.indexOf("async function sendMessage"), intake.indexOf("useEffect(() =>", intake.indexOf("async function sendMessage")));
  assert.doesNotMatch(sendBody, /setSearchSession\(null\)/);
  assert.doesNotMatch(sendBody, /runSearch\(/);
  assert.doesNotMatch(sendBody, /S\$3,200/);
});

test("backend candidate groups and explicit relaxation acceptance are visible", () => {
  assert.match(intake, /confirmed_matches/);
  assert.match(intake, /needs_confirmation/);
  assert.match(intake, /不会自动应用/);
  assert.match(intake, /proposal\.acceptance_message/);
  assert.match(results, /Confirmed matches/);
  assert.match(results, /Needs confirmation/);
  assert.doesNotMatch(results, /preference revision/);
  assert.match(results, /初步候选/);
});
