interface FolderPicker {
  postMessage(message: null): Promise<unknown>;
}

export function nativeProjectFolderPicker(staff: boolean, browser: unknown): FolderPicker | undefined {
  if (!staff) return;
  const host = browser as { webkit?: { messageHandlers?: { tosaiChooseProjectFolder?: FolderPicker } } } | undefined;
  const picker = host?.webkit?.messageHandlers?.tosaiChooseProjectFolder;
  return typeof picker?.postMessage === "function" ? picker : undefined;
}

export async function chooseNativeProjectFolder(picker: FolderPicker): Promise<string | undefined> {
  const path = await picker.postMessage(null);
  if (path == null) return;
  if (typeof path !== "string" || !path.startsWith("/") || path.length > 4096) {
    throw new Error("The folder chooser did not return a valid path.");
  }
  return path;
}
