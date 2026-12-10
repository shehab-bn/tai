"use client";

import { useState } from "react";
import { api } from "@/lib/api";

export default function ProjectEdit({ sid, change, path, undone }: {
  sid: string; change: string; path: string; undone: boolean;
}) {
  const [state, setState] = useState<"applied" | "busy" | "undone">("applied");
  const [error, setError] = useState("");

  async function undo() {
    setState("busy");
    setError("");
    try {
      await api.undoProjectEdit(sid, change);
      setState("undone");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Undo failed.");
      setState("applied");
    }
  }

  const restored = undone || state === "undone";
  return <div className="approval">
    <p><code>{path}</code> {restored ? "restored" : "updated"}</p>
    {!restored && <button className="btn" disabled={state === "busy"} onClick={undo}>Undo this change</button>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
