import { test } from "node:test";
import assert from "node:assert/strict";
import { outcomeOfFailure, sameUser } from "./session.ts";

test("only 401 means logged out; a restarting database or network error does not", () => {
  assert.equal(outcomeOfFailure(401), "logged-out");
  for (const status of [0, 429, 500, 502, 503, 504]) assert.equal(outcomeOfFailure(status), "unreachable", String(status));
});

test("a changed user or role is noticed", () => {
  const operator = { username: "operator", role: "operator" };
  assert.equal(sameUser(operator, { ...operator }), true);
  assert.equal(sameUser(operator, { username: "viewer", role: "viewer" }), false);
  assert.equal(sameUser(operator, { username: "operator", role: "viewer" }), false);  // role changed in the database
});
