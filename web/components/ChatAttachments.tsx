"use client";

import { useEffect, useRef, useState } from "react";
import { chatAttachments, type Attachment, type AttachmentLimits } from "@/lib/api";
import { attachmentLimitText, canPreview, validateFiles } from "@/lib/attachment-ui";

export function useChatAttachments(sid: string | null, limits: AttachmentLimits | undefined,
  session: () => Promise<string>) {
  const [drafts, setDrafts] = useState<Record<string, Attachment[]>>({});
  const [progress, setProgress] = useState<number>();
  const [error, setError] = useState<{ sid: string | null; text: string }>();
  const locked = useRef(false);
  const files = (sid && drafts[sid]) || [];
  const hint = limits ? attachmentLimitText(limits) : "";
  const setFiles = (id: string, update: (files: Attachment[]) => Attachment[]) =>
    setDrafts((previous) => ({ ...previous, [id]: update(previous[id] ?? []) }));

  async function add(incoming: File[]) {
    if (!limits || !incoming.length || locked.current) return;
    const invalid = validateFiles(incoming, files.length, limits);
    if (invalid) {
      setError({ sid, text: invalid });
      return;
    }
    locked.current = true;
    setError(undefined);
    setProgress(0);
    let id = sid;
    try {
      id = await session();
      const uploaded = await chatAttachments(id).upload(incoming, setProgress);
      setFiles(id, (old) => [...old, ...uploaded]);
    } catch (cause) {
      setError({ sid: id, text: (cause as Error).message });
    } finally {
      locked.current = false;
      setProgress(undefined);
    }
  }

  async function remove(file: Attachment) {
    if (!sid || locked.current) return;
    locked.current = true;
    setProgress(0);
    setError(undefined);
    try {
      await chatAttachments(sid).remove(file.id);
      setFiles(sid, (old) => old.filter(({ id }) => id !== file.id));
    } catch (cause) {
      setError({ sid, text: (cause as Error).message });
    } finally {
      locked.current = false;
      setProgress(undefined);
    }
  }

  return {
    add, remove, files, hint, progress, locked,
    clearError: () => setError(undefined),
    reportError: (id: string | null, text: string) => setError({ sid: id, text }),
    error: error?.sid === sid ? error.text : undefined,
    clear: (id: string) => setFiles(id, () => []),
  };
}

function Thumbnail({ file, url }: { file: Attachment; url: string }) {
  // Only server-sniffed and re-encoded raster images reach this element.
  // eslint-disable-next-line @next/next/no-img-element
  return canPreview(file) ? <img src={url} alt="" loading="lazy" width={48} height={48} /> : null;
}

export function AttachmentControls({ sid, attachments, disabled }: {
  sid: string | null; attachments: ReturnType<typeof useChatAttachments>; disabled: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  return <div className="attachment-controls">
    <input ref={input} type="file" multiple hidden onChange={(event) => {
      const files = Array.from(event.target.files ?? []);
      event.target.value = "";
      void attachments.add(files);
    }} />
    <button ref={button} type="button" className="btn" aria-disabled={disabled}
      onClick={() => { if (!disabled) input.current?.click(); }}>Attach files</button>
    <span className="muted small">{attachments.hint}</span>
    {attachments.progress !== undefined && <div className="attachment-progress" role="status">
      {attachments.progress < 100 ? "Updating attachments…" : "Checking uploaded files…"}
      <progress aria-label="Attachment upload progress" max={100} value={attachments.progress} />
    </div>}
    {sid && attachments.files.length > 0 && <ul className="attachment-list" aria-label="Files to send">
      {attachments.files.map((file) => <li className="attachment-chip" key={file.id}>
        <Thumbnail file={file} url={chatAttachments(sid).download(file.id)} />
        <span>{file.name}</span>
        <button type="button" className="btn" disabled={disabled} aria-label={`Remove ${file.name}`}
          onClick={() => { button.current?.focus(); void attachments.remove(file); }}>Remove</button>
      </li>)}
    </ul>}
  </div>;
}

function AnalysisPreview({ sid, id }: { sid: string; id: string }) {
  const [data, setData] = useState<{ rows?: string[][]; text?: string }>();
  useEffect(() => {
    const controller = new AbortController();
    chatAttachments(sid).preview(id, controller.signal).then((preview) => {
      if (!controller.signal.aborted) setData(preview);
    }).catch(() => { /* The download link remains available if the preview fails. */ });
    return () => controller.abort();
  }, [sid, id]);
  if (data?.rows?.length) return <div style={{ overflowX: "auto" }}>
    <table><caption>CSV preview</caption><tbody>{data.rows.map((row, index) =>
      <tr key={index}>{row.map((cell, column) => <td key={column}>{cell}</td>)}</tr>)}
    </tbody></table>
  </div>;
  return data?.text ? <pre style={{ overflowX: "auto" }}>{data.text}</pre> : null;
}

export function SentAttachments({ sid, ids, analysis }: { sid: string; ids: string[]; analysis?: boolean }) {
  const [files, setFiles] = useState<Attachment[]>();
  const [failed, setFailed] = useState(false);
  const references = ids.join(",");
  useEffect(() => {
    const controller = new AbortController();
    chatAttachments(sid).list(references.split(","), controller.signal).then((items) => {
      if (!controller.signal.aborted) setFiles(items);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [sid, references]);
  if (failed) return <p role="status">Attachments couldn’t be loaded.</p>;
  if (!files) return <p role="status">Loading attachments…</p>;
  const api = chatAttachments(sid);
  return <ul className="attachment-list" aria-label="Sent files">
    {ids.map((id) => {
      const file = files.find((item) => item.id === id);
      return <li className="attachment-chip" key={id}>
        {file ? <a href={api.download(id)} download={file.name} aria-label={`Download ${file.name}`}>
          <Thumbnail file={file} url={api.download(id)} />
          {file.name}
        </a> : "Attachment no longer available"}
        {analysis && file?.kind === "text" && <AnalysisPreview key={`${sid}:${id}`} sid={sid} id={id} />}
      </li>;
    })}
  </ul>;
}
