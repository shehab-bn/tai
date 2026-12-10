import assert from "node:assert/strict";
import { test } from "node:test";
import { api, chatAttachments, type Attachment, type AgentEvent } from "./api";
import { attachmentLimitText, canPreview, validateFiles } from "./attachment-ui";
import { groupEvents } from "./chat-events";

test("attachment limits explain count and size and reject oversized batches", () => {
  const limits = { attachment_file_bytes: 10 * 1048576, attachment_text_bytes: 1048576,
    attachment_files_per_message: 2 };
  const file = new File(["text"], "note.txt");
  assert.match(attachmentLimitText(limits), /2 files.*10 MiB.*1 MiB/);
  assert.equal(validateFiles([file, file], 1, limits), "Too many files.");
  assert.equal(validateFiles([file], 1, limits), undefined);
  assert.match(validateFiles([file], 0, { ...limits, attachment_file_bytes: 3, attachment_text_bytes: 2 })!, /size limit/);
});

test("only stored raster MIME types are eligible for an inline preview", () => {
  const file: Attachment = { id: "one", name: "literal.svg", kind: "image", mime: "image/png", size: 10 };
  assert.equal(canPreview(file), true);
  for (const mime of ["image/svg+xml", "text/html", "application/pdf"]) {
    assert.equal(canPreview({ ...file, mime }), false);
  }
  assert.equal(canPreview({ ...file, kind: "text" }), false);
  assert.equal(chatAttachments("a/b").download("outside?"), "/api/sessions/a%2Fb/attachments/outside%3F");
});

test("replayed messages preserve attachment references and send uses the same IDs in Code mode", async () => {
  const ids = ["a", "b"];
  const event: AgentEvent = { type: "user", text: "Look here", attachment_ids: ids };
  assert.deepEqual(groupEvents(JSON.parse(JSON.stringify([event]))),
    [{ kind: "user", text: "Look here", attachmentIds: ids }]);
  const fetchOriginal = globalThis.fetch;
  globalThis.fetch = (async (path, init) => {
    assert.equal(path, "/api/sessions/chat/messages");
    assert.deepEqual(JSON.parse(init?.body as string),
      { text: "Look here", profile: "route:code", code_mode: true, attachment_ids: ids });
    assert.equal(new Headers(init?.headers).get("X-TosAI"), "1");
    return Response.json({ accepted: true });
  }) as typeof fetch;
  try {
    await api.send("chat", "Look here", "route:code", true, ids);
  } finally {
    globalThis.fetch = fetchOriginal;
  }
});

test("multipart uploads set the write header, report progress and surface server refusals", async () => {
  const previous = globalThis.XMLHttpRequest;
  const file = new File(["hello"], "note.txt");
  const saved = { id: "id", name: file.name, kind: "text", mime: "text/plain", size: 5 };
  let status = 201;
  class FakeUpload {
    status = status;
    upload: { onprogress?: (event: object) => void } = {};
    onload?: () => void;
    response = status === 201 ? [saved] : { detail: "Attachment exceeds your plan's file limit." };
    open(method: string, url: string) {
      assert.equal(method, "POST");
      assert.equal(url, "/api/sessions/chat/attachments");
    }
    setRequestHeader(header: string, value: string) {
      assert.equal(header, "X-TosAI");
      assert.equal(value, "1");
    }
    send(body: FormData) {
      assert.deepEqual(body.getAll("files"), [file]);
      this.upload.onprogress?.({ lengthComputable: true, loaded: 3, total: 4 });
      this.onload?.();
    }
  }
  globalThis.XMLHttpRequest = FakeUpload as unknown as typeof XMLHttpRequest;
  try {
    const progress: number[] = [];
    assert.deepEqual(await chatAttachments("chat").upload([file], (percent) => progress.push(percent)), [saved]);
    assert.deepEqual(progress, [75]);
    status = 413;
    await assert.rejects(chatAttachments("chat").upload([file], () => {}), /plan's file limit/);
  } finally {
    globalThis.XMLHttpRequest = previous;
  }
});
