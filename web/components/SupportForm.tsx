"use client";

import { useState } from "react";
import { call, lastRequestId } from "@/lib/api";

export default function SupportForm() {
  const [addNote, setAddNote] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  return <section className="model-settings">
    <h2>Report a problem</h2>
    <form onSubmit={async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const fields = new FormData(form);
      const request_id = lastRequestId();
      setBusy(true); setMessage("");
      try {
        const result = await call<{ id: string }>("/support/reports", { method: "POST", json: {
          category: fields.get("category"), request_id, include_note: addNote, note: fields.get("note"),
        } });
        form.reset(); setAddNote(false);
        setMessage(`Report received. Reference ${result.id}.`);
      } catch (failure) {
        setMessage(failure instanceof Error ? failure.message : "Could not send the report.");
      } finally { setBusy(false); }
    }}>
      <label>Category <select name="category">
        <option value="technical">Technical problem</option><option value="billing">Billing</option>
        <option value="privacy">Privacy</option><option value="abuse">Abuse</option>
      </select></label>{" "}
      <label><input type="checkbox" checked={addNote} onChange={(e) => setAddNote(e.target.checked)} /> Include a note</label>
      {addNote && <p><label>Note <textarea name="note" maxLength={2000} /></label></p>}
      <p>The latest request reference is included when available. Chats and files stay private.</p>
      <button type="submit" className="btn" disabled={busy}>Send report</button>
      <p role="status">{message}</p>
    </form>
    <a href="/about/help">Help center</a> · <a href="/about/status">Service status</a>
  </section>;
}
