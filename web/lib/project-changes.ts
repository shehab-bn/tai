import type { AgentEvent } from "./api";

export function projectChanges(events: AgentEvent[]) {
  const diffs = new Map<string, string>();
  const undone = new Set<string>();
  const applied: { id: string; path: string }[] = [];
  for (const event of events) {
    if (event.type === "approval_needed" && event.tool === "code_apply_edit"
        && typeof event.args.diff === "string") {
      diffs.set(event.id, event.args.diff);
    } else if (event.type === "project_edit_applied") {
      applied.push({ id: event.change, path: event.path });
    } else if (event.type === "project_edit_undone") {
      undone.add(event.change);
    }
  }
  return applied.reverse().map((change) => ({
    ...change, diff: diffs.get(change.id), undone: undone.has(change.id),
  }));
}

export async function undoChanges(ids: string[], undo: (id: string) => Promise<void>) {
  let completed = 0;
  try {
    for (const id of ids) {
      await undo(id);
      completed++;
    }
    return "";
  } catch (cause) {
    const message = cause instanceof Error ? cause.message : "Undo failed.";
    return completed ? `Restored ${completed} before stopping. ${message}` : message;
  }
}
