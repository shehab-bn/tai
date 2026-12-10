"use client";

import { useState } from "react";
import { call, request, type Project, type SessionInfo } from "@/lib/api";

type Record = SessionInfo & { pinned: boolean; archived: boolean };

export default function ChatLibrary({ projects, open, changed }: {
  projects: Project[]; open: (chat: SessionInfo) => void; changed: () => void;
}) {
  const [query, setQuery] = useState("");
  const [archived, setArchived] = useState(false);
  const [items, setItems] = useState<Record[]>();
  const [editing, setEditing] = useState<Record>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function load() {
    setItems(await call<Record[]>(`/chat-library?${new URLSearchParams({ q: query, archived: String(archived) })}`));
  }

  async function perform(action: () => Promise<void>) {
    setBusy(true); setError("");
    try { await action(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Unable to update chats."); }
    finally { setBusy(false); }
  }

  async function update(chat: Record, json: object) {
    await call(`/sessions/${encodeURIComponent(chat.id)}/library`, { method: "PATCH", json });
    setEditing(undefined);
    changed();
    await load();
  }

  return <section className="model-settings">
    <h2>Chat library</h2>
    <form onSubmit={(event) => { event.preventDefault(); void perform(load); }}>
      <label>Search chats <input value={query} maxLength={120} onChange={(e) => setQuery(e.target.value)} /></label>{" "}
      <label><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Archived</label>{" "}
      <button type="submit" className="btn" disabled={busy}>Search</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {items?.length === 0 && <p>No matching chats.</p>}
    {items?.map((chat) => <article key={chat.id}>
      <h3><button type="button" className="link" onClick={() => open(chat)}>{chat.title}</button></h3>
      <button type="button" className="btn" disabled={busy} onClick={() => setEditing(chat)}>Edit chat</button>{" "}
      <button type="button" className="btn" disabled={busy} onClick={() => void perform(() => update(chat, { pinned: !chat.pinned }))}>
        {chat.pinned ? "Unpin" : "Pin"}
      </button>{" "}
      <button type="button" className="btn" disabled={busy} onClick={() => void perform(() => update(chat, { archived: !chat.archived }))}>
        {chat.archived ? "Restore" : "Archive"}
      </button>{" "}
      <button type="button" className="btn" disabled={busy || chat.busy} onClick={() => {
        if (window.confirm("Permanently delete this chat and its attachments?")) void perform(async () => {
          await request(`/sessions/${encodeURIComponent(chat.id)}`, { method: "DELETE" });
          changed();
          await load();
        });
      }}>Delete</button>{" "}
      <a href={`/api/sessions/${encodeURIComponent(chat.id)}/export?format=md`} download>Markdown</a>{" "}
      <a href={`/api/sessions/${encodeURIComponent(chat.id)}/export?format=json`} download>JSON</a>
      {editing?.id === chat.id && <form onSubmit={(event) => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        void perform(() => update(chat, {
          title: values.get("title"), ...(!chat.busy && { project_id: values.get("project") || null }),
        }));
      }}>
        <label>Title <input name="title" defaultValue={chat.title} required maxLength={120} /></label>{" "}
        <label>Project <select name="project" defaultValue={chat.project_id ?? ""} disabled={chat.busy}>
          <option value="">No project</option>
          {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
        </select></label>{" "}
        <button className="btn" type="submit" disabled={busy}>Save</button>{" "}
        <button className="btn" type="button" onClick={() => setEditing(undefined)}>Cancel</button>
      </form>}
    </article>)}
  </section>;
}
