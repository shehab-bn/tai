import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import ChatMarkdown from "../components/ChatMarkdown";
import { groupEvents } from "./chat-events";

test("streamed and replayed web answers render local Markdown links as text", () => {
  const text = "[Local](https://0x7f000001/) [Router](https://router.home.arpa/) [Source](https://example.com/)";
  for (const type of ["assistant_delta", "assistant"] as const) {
    const [answer] = groupEvents([{ type, model: "fake", text, web_derived: true }]);
    assert.equal(answer.kind, "bot");
    const html = renderToStaticMarkup(<ChatMarkdown webDerived={answer.webDerived}>{answer.texts[0]}</ChatMarkdown>);
    assert.match(html, /<span>Local<\/span> <span>Router<\/span>/);
    assert.match(html, /href="https:\/\/example.com\/" target="_blank" rel="noopener noreferrer"/);
    assert.equal((html.match(/href=/g) ?? []).length, 1);
  }
  assert.match(renderToStaticMarkup(<ChatMarkdown>{"[Local](/help)"}</ChatMarkdown>), /href="\/help"/);
});
