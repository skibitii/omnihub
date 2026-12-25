// node --test --experimental-strip-types tests/echo.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { Echoes } from "../src/echo.ts";

const SAID = "I opened your calendar, and your next appointment is at three.";

test("its own voice is ignored while it speaks", () => {
  const e = new Echoes(); e.speaks(SAID, 1000, 6000);
  assert.equal(e.is("I opened your", false, 2000), true);
  assert.equal(e.is("I opened your calendar and your next appointment", true, 4500), true);
});
test("text that arrives long after the voice stopped is still its own", () => {
  const e = new Echoes(); e.speaks(SAID, 1000, 9000);
  assert.equal(e.is("your next appointment", false, 4000), true);
  e.quiet(5000);
  assert.equal(e.is("your next appointment is at three", true, 8200), true); // the old check let this through
});
test("a late result without a first idea is recognised too", () => {
  const e = new Echoes(); e.speaks(SAID, 1000, 9000); e.quiet(5000);
  assert.equal(e.is("I opened your calendar and your next appointment is at three", true, 7000), true);
});
test("interrupting it does not turn its echo into an order", () => {
  const e = new Echoes(); e.speaks(SAID, 1000, 9000);
  assert.equal(e.is("wait open spotify", false, 3000), false);
  e.quiet(3000);
  assert.equal(e.is("wait open spotify please", true, 4200), false);
  assert.equal(e.is("I opened your calendar", true, 5000), true);
});
test("a person who answers with the same words is heard", () => {
  const e = new Echoes(); e.speaks("Do you want me to open your calendar?", 1000, 9000); e.quiet(3000);
  assert.equal(e.is("open your", false, 5500), false);
  assert.equal(e.is("open your calendar", true, 6500), false);
});
test("stop always counts, other talk too", () => {
  const e = new Echoes(); e.speaks("Say stop when you want me to stop now.", 1000, 9000);
  assert.equal(e.is("stop", true, 2000), false);
  assert.equal(e.is("stop now", true, 3000), false);
  assert.equal(e.is("what is the weather like tomorrow", true, 4000), false);
});
test("two answers right after each other are heard as one", () => {
  const e = new Echoes(); e.speaks("The timer is set.", 1000, 2600); e.speaks("Anything else today?", 2700, 6000);
  assert.equal(e.is("timer is set anything else today", true, 5200), true);
});
test("nothing was said, so nothing is an echo", () => {
  assert.equal(new Echoes().is("open my calendar", true, 100), false);
});
