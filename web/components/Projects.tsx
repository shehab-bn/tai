"use client";

import { useState } from "react";
import { api, type Project, type SessionInfo } from "@/lib/api";

import { chooseNativeProjectFolder, nativeProjectFolderPicker } from "@/lib/native-project-folder";

type Props = {
  staff: boolean;
  projects: Project[];
  sessions: SessionInfo[];
  sid: string | null;
  onOpen: (project: Project, sid?: string) => void;
  onCreate: (project: Project) => void;
};

export default function Projects({ staff, projects, sessions, sid, onOpen, onCreate }: Props) {
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [trail, setTrail] = useState<string[]>([]);
  const [folders, setFolders] = useState<string[]>([]);
  const [error, setError] = useState("");
  const picker = nativeProjectFolderPicker(staff, typeof window === "undefined" ? undefined : window);
  const [nativeRoot, setNativeRoot] = useState<string>();
  const root = picker ? nativeRoot : trail.at(-1);

  async function chooseFolder() {
    if (!picker) return;
    setError("");
    setBusy(true);
    try {
      const path = await chooseNativeProjectFolder(picker);
      if (path) setNativeRoot(path);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not choose a project folder.");
    } finally {
      setBusy(false);
    }
  }

  async function browse(next: string[]) {
    if (!staff) return;
    setError("");
    setBusy(true);
    try {
      setFolders(await api.projectFolders(next.at(-1)));
      setTrail(next);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not list folders.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="recents" aria-label="Projects">
      <div className="recents-title">Projects</div>
      <button className="recent" onClick={() => { setAdding(true); setNativeRoot(undefined); setError(""); if (!picker) void browse([]); }}>New project</button>
      {adding && <form onSubmit={async (event) => {
        event.preventDefault();
        setBusy(true);
        setError("");
        try {
          onCreate(await api.createProject(name, root));
          setAdding(false);
          setName("");
        } catch (e) {
          setError(e instanceof Error ? e.message : "Could not create project.");
        } finally {
          setBusy(false);
        }
      }}>
        <input aria-label="Project name" value={name} maxLength={100} onChange={(e) => setName(e.target.value)} required />
        {staff && <>
          {root && <p className="muted small">{root}</p>}
          {picker && <button type="button" disabled={busy} onClick={chooseFolder}>Choose folder…</button>}
          {!picker && root && <button type="button" disabled={busy} onClick={() => browse(trail.slice(0, -1))}>Back</button>}
          {!picker && folders.map((folder) => <button className="recent" type="button" key={folder}
            disabled={busy} onClick={() => browse([...trail, folder])}>{root ? folder.split("/").at(-1) : folder}</button>)}
          {!picker && !root && !folders.length && !busy && <p className="muted small">No allowed project folders.</p>}
        </>}
        <button disabled={busy || (staff && !root)}>Create project</button>
        <button type="button" disabled={busy} onClick={() => setAdding(false)}>Cancel</button>
        {error && <p role="alert">{error}</p>}
      </form>}
      {projects.map((project) => <div key={project.id}>
        <button className="recent" title={`New chat in ${project.name}`} onClick={() => onOpen(project)}>
          {project.name} <span aria-hidden="true">+</span>
        </button>
        {[...sessions].reverse().filter((chat) => chat.project_id === project.id).map((chat) =>
          <button key={chat.id} className={sid === chat.id ? "recent on" : "recent"}
            onClick={() => onOpen(project, chat.id)}>{chat.title}</button>)}
      </div>)}
    </section>
  );
}
