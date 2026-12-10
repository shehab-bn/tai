"use client";

import { useCallback, useEffect, useState } from "react";
import { api, clearRequestId, ApiError, type Approval, type Me, type Project, type SessionInfo } from "@/lib/api";
import Login from "@/components/Login";
import Chat, { resetChatCache } from "@/components/Chat";
import Approvals from "@/components/Approvals";
import ClientServers from "@/components/ClientServers";
import Servers from "@/components/Servers";
import Audit from "@/components/Audit";
import Users from "@/components/Users";
import Projects from "@/components/Projects";
import Schedules from "@/components/Schedules";
import ShareSettings from "@/components/ShareSettings";
import { LanguageSettings, LocaleProvider, useLocale } from "@/lib/i18n";
import PromptLibrary from "@/components/PromptLibrary";
import AnswerTone from "@/components/AnswerTone";
import ChatLibrary from "@/components/ChatLibrary";
import CompanionDevices from "@/components/CompanionDevices";
import PluginDirectory from "@/components/PluginDirectory";
import Skills from "@/components/Skills";
import InstallApp from "@/components/InstallApp";
import SupportForm from "@/components/SupportForm";
import ClientKeys from "@/components/ClientKeys";
import DataRights from "@/components/DataRights";
import AccountSecurity from "@/components/AccountSecurity";
import BrainSources from "@/components/BrainSources";
import SavedMemory from "@/components/SavedMemory";
import CustomInstructions from "@/components/CustomInstructions";
import RepoCredentials from "@/components/RepoCredentials";
import CodeWorkspace from "@/components/CodeWorkspace";
import { IconList, IconPlus, IconServer, IconShield, IconSidebar, Mark } from "@/components/Icons";

type View = "chat" | "approvals" | "servers" | "audit" | "users" | "code" | "repo-credentials" | "settings" | "library" | "prompts";

export default function Home() {
  const [me, setMe] = useState<Me | null>(null);
  const [checked, setChecked] = useState(false);
  const signedOut = useCallback(() => {
    resetChatCache();
    clearRequestId();
    setMe(null);
  }, []);

  useEffect(() => {
    api.me().then(setMe).catch(() => {}).finally(() => setChecked(true));
  }, []);

  if (!checked) return null;
  if (!me) return <Login onIn={setMe} />;
  return <LocaleProvider key={`${me.org_id}:${me.user}`}><Workspace me={me} signedOut={signedOut} /></LocaleProvider>;
}

function Workspace({ me, signedOut }: { me: Me; signedOut: () => void }) {
  const { t } = useLocale();
  const [view, setView] = useState<View>("chat");
  const [pending, setPending] = useState<Approval[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProject] = useState<Project>();
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [sid, setSid] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [open, setOpen] = useState(true);

  useEffect(() => {
    if (window.innerWidth < 800) setOpen(false);
    api.sessions().then(setSessions).catch(() => {});
    if (me.staff_tools || me.coding) api.projects().then(setProjects).catch(() => {});
  }, [me.staff_tools, me.coding]);

  useEffect(() => {
    let alive = true;
    const tick = () =>
      api.approvals().then((a) => alive && setPending(a)).catch((e) => {
        if (alive && e instanceof ApiError && e.status === 401) signedOut();
      });
    tick();
    const t = setInterval(tick, 2000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [signedOut]);

  const go = (v: View) => {
    setView(v);
    if (window.innerWidth < 800) setOpen(false);
  };
  const newChat = () => {
    setProject(undefined);
    setSid(null);
    go("chat");
  };
  const initials = (me.name || me.user).slice(0, 2).toUpperCase();

  return (
    <div className={open ? "shell" : "shell closed"}>
      <aside className="side">
        <div className="side-top">
          <div className="brand">
            <Mark size={22} /> TosAI
          </div>
          <button className="icon-btn" onClick={() => setOpen(false)} title="Close sidebar">
            <IconSidebar />
          </button>
        </div>

        <button className="side-new" onClick={newChat}>
          <span className="plus">
            <IconPlus size={14} />
          </span>
          {t.newChat}
        </button>

        <nav className="side-nav">
          {me.prompt_library && <button className={view === "prompts" ? "on" : ""} onClick={() => go("prompts")}>
            <IconList /> {t.prompts}
          </button>}
          {me.chat_library && <button className={view === "library" ? "on" : ""} onClick={() => go("library")}>
            <IconList /> {t.library}
          </button>}
          <button className={view === "approvals" ? "on" : ""} onClick={() => go("approvals")}>
            <IconShield /> {t.approvals}
            {pending.length > 0 && <b className="badge">{pending.length}</b>}
          </button>
          {me.coding && sid && <button className={view === "code" ? "on" : ""} onClick={() => go("code")}>
            <IconList /> {t.code}
          </button>}
          {me.repo_credentials && <button className={view === "repo-credentials" ? "on" : ""} onClick={() => go("repo-credentials")}>
            <IconShield /> {t.repos}
          </button>}
          {(me.staff_tools || me.client_servers) && <button className={view === "servers" ? "on" : ""} onClick={() => go("servers")}>
            <IconServer /> {t.servers}
          </button>}
          {me.role === "admin" && (
            <button className={view === "audit" ? "on" : ""} onClick={() => go("audit")}>
              <IconList /> {t.audit}
            </button>
          )}
          {me.role === "admin" && (
            <button className={view === "users" ? "on" : ""} onClick={() => go("users")}>
              <IconList /> {t.users}
            </button>
          )}
          <button className={view === "settings" ? "on" : ""} onClick={() => go("settings")}>{t.settings}</button>
          {me.platform_admin && <a className="link" href="/admin">Platform admin</a>}
        </nav>

        {(me.staff_tools || me.coding) && <Projects staff={me.staff_tools} projects={projects} sessions={sessions} sid={sid}
          onOpen={(selected, id) => { setProject(selected); setSid(id ?? null); go("chat"); }}
          onCreate={(created) => {
            setProjects((current) => [...current, created]);
            setProject(created);
            setSid(null);
            go("chat");
          }} />}
        <div className="recents">
          <div className="recents-title">{t.recents}</div>
          {[...sessions].reverse().filter((s) => !projects.some((p) => p.id === s.project_id)).map((s) => (
            <button
              key={s.id}
              className={view === "chat" && s.id === sid ? "recent on" : "recent"}
              onClick={() => {
                setProject(undefined);
                setSid(s.id);
                go("chat");
              }}
              title={s.title}
            >
              {s.title}
            </button>
          ))}
          {!sessions.length && <p className="muted small">Your chats will show up here.</p>}
        </div>

        <div className="side-user">
          <div className="avatar">{initials}</div>
          <div className="side-user-text">
            <div className="name">{me.name || me.user}</div>
            <div className="muted small">{me.role}</div>
          </div>
          <button
            className="link small"
            onClick={async () => {
              await api.logout().catch(() => {});
              signedOut();
            }}
          >
            {t.signOut}
          </button>
        </div>
      </aside>

      <main className="main">
        {!open && (
          <div className="floating-top">
            <button className="icon-btn" onClick={() => setOpen(true)} title="Open sidebar">
              <IconSidebar />
            </button>
            <button className="icon-btn" onClick={newChat} title="New chat">
              <IconPlus />
            </button>
          </div>
        )}
        {view === "chat" && (
          <Chat
            me={me}
            sid={sid}
            project={project}
            savedProfile={sessions.find((s) => s.id === sid)?.profile}
            onProfile={(id, profile) => setSessions((xs) => xs.map((x) => (x.id === id ? { ...x, profile } : x)))}
            pending={pending}
            draft={draft}
            clearDraft={() => setDraft("")}
            onCreated={(s) => {
              setSessions((x) => [...x, s]);
              setSid(s.id);
            }}
            onTitle={(id, title) => setSessions((xs) => xs.map((x) => (x.id === id ? { ...x, title } : x)))}
          />
        )}
        {view === "code" && sid && me.coding && <CodeWorkspace key={sid} sid={sid} repoImport={me.repo_import} onBack={() => go("chat")} />}
        {view === "repo-credentials" && me.repo_credentials && <RepoCredentials />}
        {view === "prompts" && me.prompt_library && <PromptLibrary admin={me.role === "admin"}
          insert={(text) => { setDraft(text); go("chat"); }} />}
        {view === "library" && me.chat_library && <ChatLibrary projects={projects}
          changed={() => { void api.sessions().then(setSessions); }}
          open={(chat) => { setProject(projects.find((item) => item.id === chat.project_id)); setSid(chat.id); go("chat"); }} />}
        {view === "settings" && <div><LanguageSettings /><AccountSecurity /><Skills admin={me.role === "admin"} /><PluginDirectory admin={me.role === "admin"} />{me.org_id !== 1 && <CompanionDevices />}{me.support_reports && <SupportForm />}{me.pwa_install && <InstallApp />}<DataRights admin={me.role === "admin"} />{me.role === "admin" && !me.staff_tools && <ClientKeys />}{me.role === "admin" && <AnswerTone />}<CustomInstructions /><SavedMemory />{me.role === "admin" && <BrainSources />}<ShareSettings /><Schedules onOpen={(id) => { setProject(undefined); setSid(id); go("chat"); }} /></div>}
        {view === "approvals" && <Approvals me={me} pending={pending} />}
        {view === "servers" && me.client_servers && <ClientServers canManage={me.role === "admin"} />}
        {view === "servers" && me.staff_tools && (
          <Servers
            onAsk={(q) => {
              setDraft(q);
              setSid(null);
              go("chat");
            }}
          />
        )}
        {view === "users" && me.role === "admin" && <Users currentUser={me.user} />}
        {view === "audit" && me.role === "admin" && <Audit />}
      </main>
    </div>
  );
}
