import assert from "node:assert/strict";
import { test } from "node:test";
import { createElement, createRef } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ChatComposer from "../components/ChatComposer";

test("composer has a single alert for the latest upload or send error", () => {
  const render = (error?: string) => renderToStaticMarkup(createElement(ChatComposer, {
    sid: "chat",
    attachments: {
      files: [], hint: "2 files per message", error, progress: undefined,
      locked: { current: false }, add: async () => {}, remove: async () => {},
      clear: () => {}, clearError: () => {}, reportError: () => {},
    },
    attachmentsDisabled: false, sendingLock: { current: false }, box: createRef<HTMLTextAreaElement>(),
    busy: false, empty: true, role: "viewer", text: "", setText() {}, async send() {},
    coding: false, codeMode: false, profile: "default", options: [],
    selectProfile() {}, selectMode() {},
  }));
  const vision = render("This model can't read these images.");
  assert.equal(vision.match(/role="alert"/g)?.length, 1);
  assert.match(vision, /read these images/);
  assert.doesNotMatch(render(), /role="alert"|read these images/);
  const upload = render("Upload refused.");
  assert.equal(upload.match(/role="alert"/g)?.length, 1);
  assert.match(upload, /Upload refused/);
  assert.doesNotMatch(upload, /read these images/);
});
