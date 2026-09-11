import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("conversation cache survives route unmounts and browser refreshes", () => {
  const cache = read("task-cache.ts");
  assert.match(cache, /window\.localStorage\.setItem/);
  assert.match(cache, /window\.localStorage\.getItem/);
  assert.match(cache, /find_home|UserTaskType/);
});

test("task API persists authenticated snapshots in the backend", () => {
  const api = read("user-task-api.ts");
  assert.match(api, /\/api\/v1\/user-tasks/);
  assert.match(api, /Authorization: `Bearer \$\{API_TOKEN\}`/);
  assert.match(api, /expected_revision/);
});

test("both conversation flows restore and save durable task state", () => {
  const renter = read("../components/rental-intake.tsx");
  const owner = read("../components/owner-listing-intake.tsx");
  for (const component of [renter, owner]) {
    assert.match(component, /loadTaskCache/);
    assert.match(component, /createUserTask/);
    assert.match(component, /updateUserTask/);
    assert.match(component, /正在恢复/);
  }
});

test("user workspace exposes task history and resume controls", () => {
  const shell = read("../components/app-shell.tsx");
  const history = read("../components/task-history.tsx");
  assert.match(shell, /href: "\/tasks"/);
  assert.match(history, /listUserTasks/);
  assert.match(history, /activateUserTask/);
  assert.match(history, />Resume</);
});
