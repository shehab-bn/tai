"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";
import { expandPrompt, promptShortcut } from "@/lib/prompts";

type Prompt = { id: string; title: string; text: string; organization: boolean; starter: boolean; editable: boolean; variables: string[] };
const path = "/settings/prompts";
const shortcutNames = ["/summarize", "/translate", "/explain", "/fix"];

export default function PromptLibrary({ admin, insert }: { admin: boolean; insert: (draft: string) => void }) {
  const [items, setItems] = useState<Prompt[]>([]);
  const [selected, setSelected] = useState<Prompt>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function load() { setItems(await call<Prompt[]>(path)); }
  useEffect(() => { void load().catch(() => setError("Could not load prompts.")); }, []);

  async function perform(action: () => Promise<void>) {
    setError(""); setBusy(true);
    try { await action(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Prompt request failed."); }
    finally { setBusy(false); }
  }
  return <section className="model-settings">
    <h2>Prompt library</h2>
    <p>Choose a prompt to put it in the composer.</p>
    {shortcutNames.map((name) => <button className="btn" type="button" key={name}
      onClick={() => insert(promptShortcut(name))}>{name}</button>)}
    {error && <p role="alert">{error}</p>}
    <ul>{items.map((item) => <li key={item.id}>
      <button className="btn" type="button" onClick={() => {
        if (item.variables.length) setSelected(item);
        else insert(item.text);
      }}>{item.title}</button>
      {item.starter ? " · Starter" : item.organization ? " · Organization template" : ""}
      {item.editable && <button className="btn" type="button" disabled={busy} onClick={() => {
        void perform(async () => { await call(`${path}/${item.id}`, { method: "DELETE" }); await load(); });
      }}>Delete {item.title}</button>}
    </li>)}</ul>
    {selected && <form onSubmit={(event) => {
      event.preventDefault();
      const entries = Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
      insert(expandPrompt(selected.text, entries));
    }}>
      {selected.variables.map((key) => <p key={key}><label>{key} <input name={key} required maxLength={512} /></label></p>)}
      <button className="btn" type="submit">Insert draft</button>{" "}
      <button className="btn" type="button" onClick={() => setSelected(undefined)}>Cancel</button>
    </form>}
    <form onSubmit={(event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const fields = new FormData(form);
      void perform(async () => {
        await call(path, { method: "POST", json: { title: fields.get("title"), text: fields.get("text"),
          organization: fields.get("org") === "on", starter: fields.get("starter") === "on" } });
        form.reset(); await load();
      });
    }}>
      <fieldset disabled={busy}>
        <legend>Save a prompt</legend>
        <p><label>Title <input name="title" maxLength={80} required /></label></p>
        <p><label>Prompt <textarea name="text" maxLength={4096} required /></label></p>
        {admin && <p><label><input type="checkbox" name="org" /> Organization template</label>{" "}
          <label><input type="checkbox" name="starter" /> Starter</label></p>}
        <button className="btn" type="submit">Save prompt</button>
      </fieldset>
    </form>
  </section>;
}
