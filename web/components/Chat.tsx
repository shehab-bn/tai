"use client";
import { useEffect, useRef, useState } from "react";
import { api, type AgentEvent, type Approval, type EventBatch, type Me, type Project, type SessionInfo } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { promptShortcut } from "@/lib/prompts";
import ResearchPanel from "./ResearchPanel";
import GenerateImage from "./GenerateImage";
import ChatTranscript from "./ChatTranscript";
import ProjectTerminal from "./ProjectTerminal";
import ShareChat from "./ShareChat";
import Artifacts from "./Artifacts";
import MemoryProposal from "./MemoryProposal";
import ChatComposer from "./ChatComposer";
import { useChatAttachments } from "./ChatAttachments";
import ProjectEdit from "./ProjectEdit";
import ProjectFiles from "./ProjectFiles";
import ApprovalCard from "./ApprovalCard";
import { Mark } from "./Icons";
type Props = {
  me: Me;
  sid: string | null;
  savedProfile?: string;
  project?: Project;
  onProfile: (id: string, profile: string) => void;
  pending: Approval[];
  draft: string;
  clearDraft: () => void;
  onCreated: (s: SessionInfo) => void;
  onTitle: (id: string, title: string) => void;
};
const logs: Record<string, AgentEvent[]> = {};
const cursors: Record<string, number> = {};
export function resetChatCache() {
  for (const k of Object.keys(logs)) delete logs[k];
  for (const k of Object.keys(cursors)) delete cursors[k];
}
function greeting(name: string) {
  const h = new Date().getHours();
  const part = h < 5 ? "Working late" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
  return `${part}, ${name.split(/[@\s]/)[0]}`;
}
export default function Chat({ me, sid, savedProfile, project, onProfile, pending, draft, clearDraft, onCreated, onTitle }: Props) {
  const { t } = useLocale();
  const [filesFor, setFilesFor] = useState<string | null>(null);
  const filesOpen = Boolean(project && sid && filesFor === sid);
  const [events, setEvents] = useState<AgentEvent[]>(sid ? logs[sid] ?? [] : []);
  const [turnBusy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const busy = turnBusy || sending;
  const [text, setText] = useState("");
  const [routes, setRoutes] = useState<{ profile: string; label: string; vision?: boolean; chat_only?: boolean }[]>([]);
  const context = sid ?? project?.id ?? "";
  const [selection, setSelection] = useState<{ context: string; profile: string }>();
  const [mode, setMode] = useState<{ context: string; code: boolean }>();
  const codeMode = mode?.context === context ? mode.code : Boolean(project) || savedProfile === "route:code";
  const options = routes.filter((route) => !codeMode || !route.chat_only).map((r) => ({ id: r.profile, label: r.label, vision: r.vision }));
  const codeProfile = options.find((p) => p.id === "route:code")?.id;
  const chatProfile = options.find((p) => p.id !== "route:code")?.id ?? codeProfile;
  const preferred = (codeMode ? codeProfile ?? chatProfile : chatProfile) ?? "default";
  const candidate = selection?.context === context ? selection.profile : savedProfile ?? preferred;
  const profile = candidate && options.some((p) => p.id === candidate) ? candidate : preferred;
  const bottom = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    let active = true;
    api.availableRoutes().then((items) => {
      if (!active) return;
      setRoutes(items);
    }).catch(() => {});
    return () => { active = false; };
  }, [sid, me.staff_tools]);

  useEffect(() => {
    setEvents(sid ? logs[sid] ?? [] : []);
    setBusy(false);
    box.current?.focus();
  }, [sid]);

  useEffect(() => {
    if (draft) {
      setText(draft);
      clearDraft();
    }
  }, [draft, clearDraft]);

  useEffect(() => {
    const t = box.current;
    if (!t) return;
    t.style.height = "auto";
    t.style.height = Math.min(t.scrollHeight, 240) + "px";
  }, [text]);

  useEffect(() => {
    if (!sid) return;
    const stream = api.stream(sid, cursors[sid] ?? 0);
    stream.onmessage = (message) => {
      const batch: EventBatch = JSON.parse(message.data);
      cursors[sid] = batch.next;
      if (batch.events.length) {
        logs[sid] = [...(logs[sid] ?? []), ...batch.events];
        setEvents(logs[sid]);
      }
      setBusy(batch.busy);
    };
    return () => {
      stream.onmessage = null;
      stream.close();
    };
  }, [sid]);

  useEffect(() => {
    void bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [events, pending.length, busy]);
  const selectionContext = useRef(context);
  const sendingLock = useRef(false);
  useEffect(() => { selectionContext.current = context; }, [context]);
  async function getSession(title = "New chat") {
    if (sid) return sid;
    const { id } = await api.newSession(profile, project?.id);
    if (selectionContext.current !== context) throw new Error("The active chat changed. Try again.");
    setMode({ context: id, code: codeMode });
    onCreated({ id, profile, project_id: project?.id, busy: false, title });
    return id;
  }
  const attachments = useChatAttachments(sid, me.attachment_limits, getSession);
  const attachmentsDisabled = busy || attachments.progress !== undefined || !options.length || !me.attachment_limits;

  async function send(e?: React.FormEvent) {
    e?.preventDefault();
    const msg = text.trim();
    if (me.prompt_library && promptShortcut(msg)) {
      setText(promptShortcut(msg));
      box.current?.focus();
      return;
    }
    if ((!msg && !attachments.files.length) || busy || sendingLock.current || attachments.locked.current || !options.length) return;
    const title = (msg || attachments.files[0]?.name || "New chat").slice(0, 60);
    attachments.clearError();
    sendingLock.current = true;
    setSending(true);
    let id = sid;
    try {
      id = await getSession(title);
      if (sid && !(logs[id] ?? []).some((x) => x.type === "user")) onTitle(id, title);
      const ids = attachments.files.map(({ id }) => id);
      await api.send(id, msg, profile, codeMode, ids.length ? ids : undefined);
      onProfile(id, profile);
      attachments.clear(id);
      if (selectionContext.current === (sid ?? id) || selectionContext.current === context) setText("");
    } catch (e) {
      if (selectionContext.current === (id ?? context) || selectionContext.current === context) attachments.reportError(id, e instanceof Error ? e.message : "Couldn't send that.");
    } finally {
      sendingLock.current = false;
      setSending(false);
    }
  }

  const undone = new Set(events.flatMap((event) => event.type === "project_edit_undone" ? [event.change] : []));
  const mine = pending.filter((p) => p.session === sid);
  const empty = !events.length;
  const projectHeader = project && <header className="project-chat-header">
    <strong>{project.name}</strong> {project.root && <span className="muted small">{project.root}</span>}
    {sid && <button className="btn" aria-expanded={filesOpen}
      onClick={() => setFilesFor(filesOpen ? null : sid)}>Files</button>}
  </header>;
  const composer = <ChatComposer sid={sid} attachments={attachments} attachmentsDisabled={attachmentsDisabled}
    sendingLock={sendingLock} box={box} busy={busy} empty={empty} role={me.role} speechToText={me.speech_to_text}
    text={text} setText={setText} send={send} coding={Boolean(me.staff_tools || me.coding)}
    codeMode={codeMode} profile={profile} options={options}
    selectProfile={(value) => setSelection({ context, profile: value })}
    selectMode={(code) => {
      setMode({ context, code });
      setSelection({ context, profile: (code ? codeProfile ?? chatProfile : chatProfile) ?? "default" });
    }} />;
  const imageComposer = me.image_generation && <GenerateImage key={project?.id ?? "chat"} sid={sid}
    session={() => getSession("Generated image")} disabled={busy || !options.length} />;
  const withFiles = (chat: React.ReactNode) => sid && (filesOpen || me.artifacts || me.deep_research)
    ? <div className="project-chat-layout">{chat}<div>
      {filesOpen && <ProjectFiles key={sid} sid={sid} events={events} canUndo={me.role !== "viewer"} />}
      {me.artifacts && <Artifacts key={sid} sid={sid} events={events} />}
      {me.deep_research && <ResearchPanel key={sid} sid={sid} events={events} />}
    </div></div> : chat;
  if (empty) {
    return withFiles(
      <div className="welcome">
        {projectHeader}
        <div className="welcome-inner">
          <h1 className="serif greet">
            <Mark size={34} /> {greeting(me.name || me.user)}
          </h1>
          {composer}
          {imageComposer}
          <div className="starters">
            {(me.staff_tools ? [
              "Health check dash-toshost",
              "Why is nginx failing on uknode?",
              "Which servers have the least free disk?",
              "Open toshost.com and check it loads",
            ] : ["Help me understand this code", "Help me debug an issue"]).map((q) => (
              <button key={q} className="starter" onClick={() => setText(q)}>
                {q}
              </button>
            ))}
          </div>
        </div>
      </div>
    );
  }
  return withFiles(
    <div className="conversation">
      {projectHeader}
      {sid && me.chat_sharing && <ShareChat key={sid} sid={sid} disabled={busy} />}
      <div className="scroll">
        <div className="column">
          <ChatTranscript key={sid ?? "draft"} events={events} sid={sid} options={options} readAloud={me.text_to_speech} feedback={me.chat_library} />
          {sid && events.map((event) => event.type === "project_edit_applied" && (
            <ProjectEdit key={event.change} sid={sid} change={event.change} path={event.path}
              undone={undone.has(event.change)} />
          ))}
          {sid && project && <ProjectTerminal key={sid} sid={sid} events={events} busy={turnBusy} />}
          {sid && events.map((event) => event.type === "memory_proposal" &&
            <MemoryProposal key={event.proposal} sid={sid} proposal={event.proposal} />)}
          {mine.map((a) => (
            <ApprovalCard key={a.id} a={a} me={me} />
          ))}
          {busy && !mine.length && (
            <div className="working">
              <Mark size={20} />
              <span className="shimmer">{t.working}</span>
            </div>
          )}
          {sid && turnBusy && me.live_turn_progress && <button type="button" className="btn" onClick={() => {
            void api.stopTurn(sid).catch((error: Error) => attachments.reportError(sid, error.message));
          }}>Stop response</button>}
          <div ref={bottom} className="bottom-pad" />
        </div>
      </div>
      <div className="composer-dock">
        <div className="column">
          {composer}
          {imageComposer}
          <p className="disclaimer">TosAI can make mistakes. Every change waits for your approval.</p>
        </div>
      </div>
    </div>
  );
}
