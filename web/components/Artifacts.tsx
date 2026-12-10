"use client";

import { useEffect, useState } from "react";
import type { AgentEvent } from "@/lib/api";
import { artifactProposal, artifacts, type ArtifactDetail, type ArtifactVersion } from "@/lib/artifacts";

export function ArtifactPreview({ document }: { document: string }) {
  return <iframe title="Artifact preview" sandbox="" referrerPolicy="no-referrer" srcDoc={document}
    style={{ width: "100%", minHeight: "20rem", border: 0 }} />;
}

export default function Artifacts({ sid, events }: { sid: string; events: AgentEvent[] }) {
  const [open, setOpen] = useState(false);
  const [versions, setVersions] = useState<ArtifactVersion[]>([]);
  const [selected, setSelected] = useState<ArtifactVersion>();
  const [detail, setDetail] = useState<ArtifactDetail>();
  const [code, setCode] = useState(false);
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const latest = [...events].reverse().find((event) => event.type === "assistant");
  const proposal = latest?.type === "assistant" ? artifactProposal(latest.text) : undefined;

  useEffect(() => {
    if (!open) return;
    let active = true;
    artifacts(sid).list().then((items) => { if (active) setVersions(items); })
      .catch((failure) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [open, sid]);

  useEffect(() => {
    if (!selected) return;
    let active = true;
    artifacts(sid).read(selected).then((item) => {
      if (active) { setDetail(item); setSource(item.source); }
    }).catch((failure) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [selected, sid]);

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Artifact operation failed.");
    } finally {
      setBusy(false);
    }
  }

  function select(item: ArtifactVersion) {
    setDetail(undefined);
    setSelected(item);
  }

  return <aside aria-label="Chat artifacts">
    <button className="btn" type="button" aria-expanded={open} onClick={() => setOpen(!open)}>Artifacts</button>
    {open && <>
      {proposal && <button className="btn" type="button" disabled={busy} onClick={() => void perform(async () => {
        const saved = await artifacts(sid).save(proposal);
        setVersions((current) => [saved, ...current]);
        select(saved);
      })}>Save proposed artifact</button>}
      <label>Version <select value={selected ? `${selected.id}:${selected.version}` : ""}
        onChange={(event) => {
          const match = versions.find((item) => `${item.id}:${item.version}` === event.target.value);
          if (match) select(match);
        }}>
        <option value="" disabled>Choose a version</option>
        {versions.map((item) => <option key={`${item.id}:${item.version}`} value={`${item.id}:${item.version}`}>
          {item.title} · v{item.version}
        </option>)}
      </select></label>
      {selected && detail && <>
        <div role="group" aria-label="Artifact view">
          <button className="btn" type="button" aria-pressed={!code} onClick={() => setCode(false)}>Preview</button>
          <button className="btn" type="button" aria-pressed={code} onClick={() => setCode(true)}>Code</button>
          <a className="btn" href={artifacts(sid).download(selected)} download>Download source</a>
          <button className="btn" type="button" disabled={busy}
            onClick={() => void perform(() => navigator.clipboard.writeText(source))}>Copy source</button>
        </div>
        {code ? <form onSubmit={(event) => {
          event.preventDefault();
          void perform(async () => {
            const saved = await artifacts(sid).save({ title: detail.title, kind: detail.kind, source }, selected.id);
            setVersions((current) => [saved, ...current]);
            select(saved);
          });
        }}>
          <label>Artifact source<br /><textarea value={source} rows={12} required maxLength={65536}
            onChange={(event) => setSource(event.target.value)} /></label>
          <button className="btn" disabled={busy || source === detail.source}>Save as new version</button>
        </form> : <ArtifactPreview document={detail.preview} />}
      </>}
    </>}
    {error && <p role="alert">{error}</p>}
  </aside>;
}
