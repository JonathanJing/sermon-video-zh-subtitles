// apps/review-web/who.mjs: the header greeting says which account is signed in.
import assert from "node:assert/strict";
import test from "node:test";
import { greeting } from "../apps/review-web/who.mjs";

test("the greeting names the signed-in account", () => {
  assert.equal(greeting({ login: "someone@example.com", name: "Someone", source: "google" }),
    "欢迎你，someone@example.com");
});

test("a session without an email falls back to the name, and no viewer says nothing", () => {
  assert.equal(greeting({ login: null, name: "Someone", source: "google" }), "欢迎你，Someone");
  assert.equal(greeting({ login: "  ", name: null, source: "google" }), "");
  assert.equal(greeting(null), "");
  assert.equal(greeting({}), "");
});
