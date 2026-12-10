import type { AgentEvent } from "./api";

export function terminalRun(events: AgentEvent[]) {
  let current: { run: string; output: string; status: string; size: number } | undefined;
  const encoder = new TextEncoder();
  const decoder = new TextDecoder();
  for (const event of events) {
    if (event.type === "project_check_started") current = { run: event.run, output: "", status: "running", size: 0 };
    if (!current) continue;
    if (event.type === "project_check_terminal" && event.run === current.run) {
      const bytes = encoder.encode(event.text).slice(0, 16 * 1024 - current.size);
      current.output += decoder.decode(bytes, { stream: true });
      current.size += bytes.length;
    }
    if (event.type === "project_check_finished" && event.run === current.run) current.status = event.status;
  }
  return current;
}
