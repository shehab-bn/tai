"use client";

import { type FormEvent, useEffect, useState } from "react";
import { call } from "@/lib/api";

type Usage = { turns: number; cache_hits: number; knowledge_hits: number; estimated_tokens_saved: number };
type Sources = { enabled: boolean; sources: { id: string; chunks: number }[] };
const path = "/settings/brain/sources";

export default function BrainSources() {
  const [state, setState] = useState<Sources>();
  const [error, setError] = useState("");
  const [usage, setUsage] = useState<Usage>();
  const [status, setStatus] = useState("");
  const [pending, setPending] = useState<string>();
  useEffect(() => {
    let active = true;
    call<Sources>(path).then((result) => {
      if (active) setState(result);
    }).catch(() => {
      if (active) setError("Could not load knowledge sources.");
    });
    call<Usage>("/settings/brain/usage").then((result) => {
      if (active) setUsage(result);
    }).catch(() => {});
    return () => { active = false; };
  }, []);

  async function forget(id: string) {
    setError("");
    setPending(id);
    try {
      await call(`${path}/${encodeURIComponent(id)}`, { method: "DELETE" });
      setState((current) => current && { ...current, sources: current.sources.filter((source) => source.id !== id) });
    } catch {
      setError("Could not delete the knowledge source.");
    } finally {
      setPending(undefined);
    }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const file = new FormData(form).get("source");
    if (!(file instanceof File) || !file.size || file.size > 128 * 1024) {
      setError("Choose a text, Markdown, or PDF file up to 128 KiB.");
      return;
    }
    setError("");
    setPending("upload");
    const suffix = file.name.toLowerCase();
    const mediaType = suffix.endsWith(".pdf") ? "application/pdf"
      : suffix.endsWith(".md") ? "text/markdown" : "text/plain";
    try {
      await call(path, { method: "POST", body: file, headers: { "Content-Type": mediaType } });
      form.reset();
      setState(await call<Sources>(path));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not upload the knowledge source.");
    } finally {
      setPending(undefined);
    }
  }

  async function publish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    setError("");
    setStatus("");
    setPending("publish");
    try {
      await call("/settings/brain/answers", { method: "POST", json: {
        route: fields.get("route"), question: fields.get("question"), answer: fields.get("answer"),
        approved_public: fields.get("public") === "on",
      } });
      form.reset();
      setStatus("Public FAQ published.");
    } catch (err) {
      setError(err instanceof Error && typeof err.message === "string" ? err.message : "Could not publish the FAQ.");
    } finally {
      setPending(undefined);
    }
  }

  async function purge() {
    if (!window.confirm("Delete this organization’s cached answers?")) return;
    setError("");
    setPending("cache");
    try {
      await call("/settings/brain/answers", { method: "DELETE" });
      setStatus("Cached answers deleted.");
    } catch {
      setError("Could not delete cached answers.");
    } finally {
      setPending(undefined);
    }
  }

  if (!state && !error) return null;
  return <section className="page"><div className="page-inner">
    <h2>TosAI Brain sources</h2>
    {state?.enabled && <form onSubmit={upload}>
      <label htmlFor="brain-source">Knowledge source, up to 128 KiB</label>{" "}
      <input id="brain-source" name="source" type="file" accept=".txt,.md,.pdf" required disabled={Boolean(pending)} />{" "}
      <button type="submit" className="btn" disabled={Boolean(pending)}>{pending === "upload" ? "Uploading…" : "Add source"}</button>
    </form>}
    {state?.enabled && <form onSubmit={publish}>
      <fieldset disabled={Boolean(pending)}>
        <legend>Publish a reusable FAQ answer</legend>
        <p><label>Chat route ID <input name="route" required maxLength={96} /></label></p>
        <p><label>Exact question <input name="question" required maxLength={4096} /></label></p>
        <p><label>Approved answer <textarea name="answer" required maxLength={32768} /></label></p>
        <p><label><input type="checkbox" name="public" required /> I approve this answer for reuse and it contains no private information.</label></p>
        <button className="btn" type="submit">Publish FAQ</button>
      </fieldset>
    </form>}
    {usage && usage.turns > 0 && <p>This month: {usage.cache_hits} cache hits and {usage.knowledge_hits} knowledge hits
      across {usage.turns} eligible turns. Estimated tokens saved: {usage.estimated_tokens_saved}.</p>}
    {state && <button type="button" className="btn" disabled={Boolean(pending)} onClick={() => void purge()}>
      {pending === "cache" ? "Deleting…" : "Delete cached answers"}
    </button>}
    <p role="status">{status}</p>
    {state?.sources.length === 0 && <p>No knowledge sources are stored.</p>}
    {error && <p role="alert">{error}</p>}
    <ul>{state?.sources.map((source) => <li key={source.id}>
      <code>{source.id}</code> · {source.chunks} chunks{" "}
      <button type="button" className="btn" disabled={Boolean(pending)}
        aria-label={`Delete knowledge source ${source.id}`}
        onClick={() => { if (window.confirm("Delete this knowledge source?")) void forget(source.id); }}>
        {pending === source.id ? "Deleting…" : "Delete"}
      </button>
    </li>)}</ul>
  </div></section>;
}
