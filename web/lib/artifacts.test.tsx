import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { ArtifactPreview } from "../components/Artifacts";
import { artifactProposal } from "./artifacts";

test("preview puts the document only inside a restrictive srcdoc iframe", () => {
  const preview = renderToStaticMarkup(<ArtifactPreview document="<script>parent.document.cookie</script>" />);
  assert.ok(preview.includes('sandbox=""'));
  assert.ok(preview.includes('referrerPolicy="no-referrer"'));
  assert.ok(preview.includes("&lt;script&gt;"));
  assert.ok(!preview.includes("allow-same-origin"));
  assert.ok(!preview.includes("allow-scripts"));
});

test("extracts supported model proposals and refuses oversized source", () => {
  assert.deepEqual(artifactProposal("Explanation\n```artifact:html\n<h1>Example</h1>\n```"), {
    kind: "html", title: "Chat artifact", source: "<h1>Example</h1>",
  });
  assert.equal(artifactProposal("```artifact:html\n" + "é".repeat(33000) + "\n```"), undefined);
});
