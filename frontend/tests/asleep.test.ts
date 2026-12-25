// node --test --experimental-strip-types tests/asleep.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { wantsSleep, wantsWake } from "../src/asleep.ts";

test("asks to stop listening", () => {
  for (const t of ["Stop listening to me.", "stop listening", "Stop listening, Jarvis.", "Okay, stop listening to me now, please.", "Don't listen to me.", "Can you stop listening to me for a while?",
    "Stop listening to me until I say your name.", "Stop listening until I say Jarvis again", "Do not listen to what I say", "Quit listening", "Mute your microphone", "Turn your mic off"]) assert.equal(wantsSleep(t, "Jarvis"), true, t);
});
test("other wishes stay wishes", () => {
  for (const t of ["Stop", "Stop the music", "Stop listening to that song and play jazz", "Don't listen to the TV", "Don't listen to him", "I like listening to music", "Mute the microphone", "Mute", "Don't stop listening to me",
    "Write that he should stop listening to me", "Listen to me"]) assert.equal(wantsSleep(t, "Jarvis"), false, t);
});
test("any name works", () => {
  assert.equal(wantsSleep("Stop listening, big guy", "Big Guy"), true);
  assert.equal(wantsSleep("Stop listening, Jarvis", "Friday"), false);
});
test("listens again", () => {
  for (const t of ["Start listening", "Listen to me again", "wake up", "You can listen to me again"]) assert.equal(wantsWake(t, "Jarvis"), true, t);
  for (const t of ["Listen to the news", "Wake me up at 7", "Start listening to jazz"]) assert.equal(wantsWake(t, "Jarvis"), false, t);
});
