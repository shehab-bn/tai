"use client";
import { useEffect, useState } from "react";
import { api, type AgentEvent } from "@/lib/api";
import { projectChanges, undoChanges } from "@/lib/project-changes";

export default function ProjectFiles({ sid, events, canUndo }: {
  sid: string; events: AgentEvent[]; canUndo: boolean;
}) {
  const [tab, setTab] = useState<"files" | "changes">("files");
  const [folder, setFolder] = useState("");
  const [file, setFile] = useState("");
  const [start, setStart] = useState(1);
  const [revision, setRevision] = useState(0);
  const [tree, setTree] = useState<{ folder: string; entries: string[] }>();
  const [preview, setPreview] = useState<{ file: string; start: number; content: string; nextLine?: number }>();
  const [treeError, setTreeError] = useState("");
  const [fileError, setFileError] = useState("");
  const [undoError, setUndoError] = useState("");
  const [undoing, setUndoing] = useState(false);
  const [restored, setRestored] = useState<string[]>([]);
  const changes = projectChanges(events);
  const latest = changes.length + changes.filter((change) => change.undone).length;

  useEffect(() => {
    let active = true;
    api.projectTree(sid, folder).then(({ entries }) => {
      if (active) {
        setTree({ folder, entries });
        setTreeError("");
      }
    }).catch((cause: Error) => {
      if (active) setTreeError(cause.message);
    });
    return () => { active = false; };
  }, [sid, folder, revision, latest]);

  useEffect(() => {
    if (!file) return;
    let active = true;
    api.projectFile(sid, file, start).then(({ content, next_line }) => {
      if (active) {
        setPreview({ file, start, content, nextLine: next_line });
        setFileError("");
      }
    }).catch((cause: Error) => {
      if (active) setFileError(cause.message);
    });
    return () => { active = false; };
  }, [sid, file, start, revision, latest]);

  function navigate(path: string) {
    setTreeError("");
    setFolder(path);
  }

  async function undo(ids: string[]) {
    setUndoing(true);
    setUndoError("");
    setUndoError(await undoChanges(ids, async (id) => {
      await api.undoProjectEdit(sid, id);
      setRestored((previous) => [...previous, id]);
    }));
    refresh();
    setUndoing(false);
  }

  function refresh() {
    setTreeError("");
    setFileError("");
    setRevision((value) => value + 1);
  }

  const pending = changes.filter((change) => !change.undone && !restored.includes(change.id));
  return <aside className="project-files" aria-label="Project files">
    <div className="project-files-actions">
      <button className="btn" aria-pressed={tab === "files"} onClick={() => setTab("files")}>Files</button>
      <button className="btn" aria-pressed={tab === "changes"} onClick={() => setTab("changes")}>Changes</button>
    </div>
    {tab === "files" ? <>
      <div className="project-files-actions">
        {folder && <button className="btn" onClick={() => navigate(folder.split("/").slice(0, -1).join("/"))}>Up</button>}
        <code>{folder || "/"}</code>
        <button className="btn" onClick={refresh}>Refresh</button>
      </div>
      {treeError ? <p role="alert">{treeError}</p> : tree?.folder === folder ?
        (tree.entries.length ? <ul>{tree.entries.map((entry) => {
          const path = folder ? `${folder}/${entry}` : entry;
          return <li key={entry}><button className="btn" onClick={() => {
            if (entry.endsWith("/")) navigate(path.slice(0, -1));
            else {
              setFileError("");
              setStart(1);
              setFile(path);
            }
          }}>{entry}</button></li>;
        })}</ul> : <p>No files in this folder.</p>) : <p>Loading files…</p>}
      {file && <section aria-label="File viewer">
        <strong>{file}</strong>
        {fileError ? <p role="alert">{fileError}</p> : preview?.file === file && preview.start === start ?
          <>
            {start > 1 && <button className="btn" onClick={() => setStart(1)}>First page</button>}
            {preview.nextLine !== undefined && <button className="btn"
              onClick={() => setStart(preview.nextLine ?? 1)}>Next page</button>}
            <pre>{preview.content}</pre>
          </> : <p>Loading file…</p>}
      </section>}
    </> : <>
      {canUndo && pending.length > 0 && <button className="btn" disabled={undoing} onClick={() => {
        if (window.confirm("Undo all applied changes from this chat, newest first?")) {
          void undo(pending.map((change) => change.id));
        }
      }}>Undo all from this chat</button>}
      {undoError && <p role="alert">{undoError}</p>}
      {!changes.length && <p>No applied changes in this chat.</p>}
      {changes.map((change) => {
        const done = change.undone || restored.includes(change.id);
        return <details key={change.id}>
          <summary>{change.path}{done && " · restored"}</summary>
          {change.diff === undefined ? <p>Diff unavailable.</p> : <pre>{change.diff}</pre>}
          {canUndo && !done && <button className="btn" disabled={undoing}
            onClick={() => void undo([change.id])}>Undo this change</button>}
        </details>;
      })}
    </>}
  </aside>;
}
