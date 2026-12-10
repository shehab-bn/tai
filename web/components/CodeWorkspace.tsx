"use client";

import { useState } from "react";
import { codingWorkspace } from "../lib/api";

export default function CodeWorkspace({ sid, repoImport, onBack }: {
  sid: string; repoImport?: boolean; onBack: () => void;
}) {
  const workspace = codingWorkspace(sid);
  const [files, setFiles] = useState<{ path: string; bytes: number }[] | null>(null);
  const [path, setPath] = useState("");
  const [text, setText] = useState("");
  const [diff, setDiff] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [archive, setArchive] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    setDiff("");
    try {
      await action();
    } catch (error) {
      setError(error instanceof Error ? error.message : "Workspace request failed.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="model-settings">
    <button className="btn" onClick={onBack}>Back to chat</button>
    <h2>Code workspace</h2>
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
    {files === null ? <button className="btn" disabled={busy} onClick={() => run(async () => {
      await workspace.create();
      setFiles(await workspace.list());
    })}>Open workspace</button> : <>
      <ul>
        {files.map((file) => <li key={file.path}>
          <button className="btn" disabled={busy} onClick={() => run(async () => {
            const content = await workspace.read(file.path);
            setPath(file.path);
            setText(content);
          })}>{file.path}</button> {file.bytes} bytes
        </li>)}
      </ul>
      <fieldset disabled={busy}>
        <legend>Edit a text file</legend>
        <p><label>Path <input value={path} onChange={(event) => setPath(event.target.value)} /></label></p>
        <p><label>Contents <textarea rows={12} value={text} onChange={(event) => setText(event.target.value)} /></label></p>
        <button className="btn" disabled={!path} onClick={() => run(async () => {
          await workspace.write(path, text);
          setFiles(await workspace.list());
        })}>Save file</button>
        <button className="btn" disabled={!path} onClick={() => run(async () => {
          const result = await workspace.diff(path);
          setDiff(result.binary ? "Binary file changed." : result.diff || "No text changes.");
        })}>Show diff</button>
        <button className="btn" disabled={!files.some((file) => file.path === path)} onClick={() => run(async () => {
          await workspace.remove(path);
          setText("");
          setFiles(await workspace.list());
        })}>Delete file</button>
        {diff && <pre>{diff}</pre>}
      </fieldset>
      {repoImport && <form method="post" onSubmit={(event) => {
        event.preventDefault();
        if (!window.confirm("Replace all files in this workspace?")) return;
        const form = event.currentTarget;
        const values = new FormData(form);
        const token = String(values.get("token"));
        (form.elements.namedItem("token") as HTMLInputElement).value = "";
        void run(async () => {
          await workspace.importRepo(String(values.get("url")), String(values.get("branch")), token);
          setPath("");
          setText("");
          setFiles(await workspace.list());
        });
      }}>
        <fieldset disabled={busy}>
          <legend>Repository archive</legend>
          <p><label>HTTPS repository URL <input name="url" type="url" required /></label></p>
          <p><label>Branch <input name="branch" required maxLength={128} /></label></p>
          <p><label>Read-only token <input name="token" type="password" autoComplete="off"
            maxLength={2048} /></label></p>
          <button className="btn" type="submit">Import repository</button>
        </fieldset>
      </form>}
      <fieldset disabled={busy}>
        <legend>ZIP archive</legend>
        <p><label>ZIP file <input type="file" accept=".zip,application/zip"
          onChange={(event) => setArchive(event.target.files?.[0] ?? null)} /></label></p>
        <button className="btn" disabled={!archive} onClick={() => {
          if (!archive || !window.confirm("Replace all files in this workspace?")) return;
          void run(async () => {
            await workspace.upload(archive);
            setPath("");
            setText("");
            setFiles(await workspace.list());
          });
        }}>Import ZIP</button>
        <a className="btn" href={workspace.download}>Download ZIP</a>
      </fieldset>
    </>}
  </section>;
}
