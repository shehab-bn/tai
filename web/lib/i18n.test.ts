import assert from "node:assert/strict";
import { test } from "node:test";
import { catalog, formatLocale } from "./i18n";

test("Bangla UI covers the primary catalog and formats Bengali numbers", () => {
  assert.deepEqual(Object.keys(catalog.bn).sort(), Object.keys(catalog.en).sort());
  assert.match(catalog.bn.composer, /[\u0980-\u09ff]/);
  assert.match(formatLocale("bn").number.format(12), /[\u09e6-\u09ef]/);
  assert.equal(formatLocale("en").number.format(12), "12");
});
