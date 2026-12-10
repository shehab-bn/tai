"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

export default function MemoryProposal({ sid, proposal }: { sid: string; proposal: string }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api.memoryProposal(sid, proposal).then((item) => { if (active) setText(item.text); }).catch(() => {});
    return () => { active = false; };
  }, [sid, proposal]);
  if (!text) return null;

  async function decide(save: boolean) {
    setBusy(true);
    setError("");
    try {
      await api.decideMemory(sid, proposal, save);
      setText("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not update memory.");
    } finally {
      setBusy(false);
    }
  }

  return <section aria-label="Proposed memory">
    <p>{text}</p>
    <button className="btn" type="button" disabled={busy} onClick={() => void decide(true)}>Save memory</button>
    <button className="btn" type="button" disabled={busy} onClick={() => void decide(false)}>Dismiss</button>
    {error && <p role="alert">{error}</p>}
  </section>;
}
