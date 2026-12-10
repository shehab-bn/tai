import assert from "node:assert/strict";
import { test } from "node:test";
import { chooseNativeProjectFolder, nativeProjectFolderPicker } from "./native-project-folder";

test("only Staff sees the native picker and it receives no file data", async () => {
  const picker = { postMessage: async (message: null) => {
    assert.equal(message, null);
    return "/projects/Example Folder";
  } };
  const browser = { webkit: { messageHandlers: { tosaiChooseProjectFolder: picker } } };
  assert.equal(nativeProjectFolderPicker(false, browser), undefined);
  assert.equal(nativeProjectFolderPicker(true, undefined), undefined);
  assert.equal(nativeProjectFolderPicker(true, browser), picker);
  assert.equal(await chooseNativeProjectFolder(picker), "/projects/Example Folder");
});

test("cancel and malformed picker replies do not supply a folder", async () => {
  assert.equal(await chooseNativeProjectFolder({ postMessage: async () => null }), undefined);
  await assert.rejects(chooseNativeProjectFolder({ postMessage: async () => "relative" }));
});
