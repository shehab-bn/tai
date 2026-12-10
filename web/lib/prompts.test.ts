import assert from "node:assert/strict";
import { test } from "node:test";
import { expandPrompt, promptShortcut } from "./prompts";

test("shortcuts create a draft and variables expand exactly once", () => {
  assert.match(promptShortcut("/fix"), /propose/);
  assert.equal(promptShortcut("constructor"), "");
  assert.equal(expandPrompt("Hello {{name}} {{absent}}", { name: "{{other}}", other: "ignored" }),
    "Hello {{other}} {{absent}}");
});
