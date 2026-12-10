const shortcuts: Record<string, string> = {
  "/summarize": "Summarize the following in a few clear points.",
  "/translate": "Translate the following into {{language}}.",
  "/explain": "Explain the following clearly, with an example if helpful.",
  "/fix": "Find the issue and propose the smallest safe fix.",
};

export function promptShortcut(value: string) {
  return Object.hasOwn(shortcuts, value) ? shortcuts[value] : "";
}

export function expandPrompt(text: string, values: Record<string, string>) {
  return text.replace(/\{\{([a-zA-Z][a-zA-Z0-9_]{0,31})\}\}/g, (whole, key: string) =>
    Object.hasOwn(values, key) ? values[key] : whole);
}
