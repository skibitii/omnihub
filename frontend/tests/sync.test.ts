// node --test --experimental-strip-types tests/sync.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { bare, joined, mark, picked, together, what } from "../src/device/pieces.ts";

const far = (v: string, dead = false) => ({ x: { id: "f", v, dead } });
test("decides what to do with a piece", () => {
  assert.equal(what("x", { x: "1" }, {}, {}), "up");
  assert.equal(what("x", { x: "1" }, far("a"), { x: ["a", "1"] }), "");
  assert.equal(what("x", { x: "2" }, far("a"), { x: ["a", "1"] }), "up");
  assert.equal(what("x", { x: "1" }, far("b"), { x: ["a", "1"] }), "down");
  assert.equal(what("x", { x: "2" }, far("b"), { x: ["a", "1"] }), "both");
  assert.equal(what("x", { x: "1" }, far("b"), {}), "both");
  assert.equal(what("x", {}, far("b"), {}), "down");
  assert.equal(what("x", {}, far("a"), { x: ["a", "1"] }), "bury");
  assert.equal(what("x", {}, far("b"), { x: ["a", "1"] }), "down");
  assert.equal(what("x", { x: "1" }, far("b", true), { x: ["a", "1"] }), "drop");
  assert.equal(what("x", { x: "2" }, far("b", true), { x: ["a", "1"] }), "up");
  assert.equal(what("x", {}, far("b", true), { x: ["a", "1"] }), "forget");
  assert.equal(what("x", {}, far("b", true), {}), "");
});
test("picked models stay on their device", () => {
  const flow = (model?: string) => [{ id: "p", name: "P", stages: [{ id: "s", title: "S", agents: [{ role: "qa", output: "o", ...(model ? { model } : {}) }] }] }];
  assert.deepEqual(bare(flow("a/b")), flow());
  assert.deepEqual(picked(flow(), flow("a/b")), flow("a/b"));
});
test("a new device keeps its own things", () => {
  const s = (roles: string[]) => ({ roles: roles.map((id) => ({ id })), pipelines: [], endpoints: [], plugins: [], model_rules: {} }) as never;
  assert.deepEqual((joined(s(["a", "b"]), s(["b", "c"])).roles as { id: string }[]).map((r) => r.id), ["a", "b", "c"]);
});
test("a chat gets the messages of both", () => {
  const m = (id: string, created: number, content = id) => ({ id, created, content, status: "done", parts: [] }) as never;
  const r = together("t", [m("1", 1), m("3", 3)], [m("1", 1), m("2", 2)], true);
  assert.deepEqual(r.list.map((x) => x.id), ["1", "2", "3"]);
  assert.equal(r.more, true);
  assert.deepEqual(r.fresh.map((x) => x.id), ["2"]);
  assert.equal(together("t", [m("1", 1)], [m("1", 1, "new")], false).list[0].content, "new");
  assert.equal(together("t", [m("1", 1)], [m("1", 1, "new")], true).list[0].content, "1");
});
test("marks", () => { assert.notEqual(mark({ a: 1 }), mark({ a: 2 })); assert.equal(mark("x").length, 16); });
