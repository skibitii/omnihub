import assert from "node:assert/strict";
import { test } from "node:test";
import { mayInstall } from "../src/may.ts";
import { festive } from "../src/festive.ts";

const pc = { on: true, localOnly: false, step: "new", tried: false, working: false, away: 200, phone: false, first: false };
test("a new version installs only while nobody is using the device", () => {
  assert.ok(mayInstall(pc));
  assert.ok(mayInstall({ ...pc, step: "later" }));
  for (const no of [{ on: false }, { localOnly: true }, { step: "loading" }, { tried: true }, { working: true }, { away: 20 }]) assert.ok(!mayInstall({ ...pc, ...no }), JSON.stringify(no));
  assert.ok(mayInstall({ ...pc, phone: true, away: 6, first: true }) && !mayInstall({ ...pc, phone: true, away: 600 }));
});
test("the hat comes and goes by itself", () => {
  assert.ok(festive(new Date(2026, 11, 1)) && festive(new Date(2027, 0, 6)));
  assert.ok(!festive(new Date(2027, 0, 7)) && !festive(new Date(2026, 10, 30)));
});
