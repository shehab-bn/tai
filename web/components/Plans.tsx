"use client";

import ResearchPlanControls from "./ResearchPlanControls";
import PaidMediaPlan from "./PaidMediaPlan";
import { FormEvent, useEffect, useState } from "react";
import { api, call, ModelRoute, Plan, Usage } from "../lib/api";

const limits = [
  ["web_searches_per_day", "Web searches per day (UTC)"],
  ["web_pages_per_day", "Page reads per day (UTC)"],
  ["monthly_tokens", "Monthly tokens"],
  ["requests_per_minute", "Requests per minute"],
  ["max_chat_chars", "Chat length (characters)"],
  ["max_users", "Users"],
  ["max_servers", "Servers"],
  ["server_concurrency", "Concurrent server commands"],
  ["server_commands_per_hour", "Server commands per hour"],
  ["server_timeout_seconds", "Server command timeout (seconds)"],
  ["server_output_bytes", "Server command output (bytes)"],
  ["max_workspaces", "Coding workspaces"],
  ["workspace_bytes", "Storage per workspace (bytes)"],
  ["workspace_concurrency", "Concurrent workspace runs"],
  ["workspace_idle_days", "Workspace idle expiry (days)"],
  ["attachment_file_bytes", "Image or PDF upload (bytes)"],
  ["attachment_text_bytes", "Text upload (bytes)"],
  ["attachment_files_per_message", "Attachments per message"],
  ["attachment_chat_bytes", "Attachment storage per chat (bytes)"],
  ["attachment_org_bytes", "Attachment storage per organization (bytes)"],
  ["attachment_memory_images", "Remembered images per chat"],
  ["attachment_memory_tokens", "Attachment input tokens per chat turn"],
  ["attachment_uploads_per_hour", "Attachment uploads per hour"],
] as const;
const tools = ["browser", "media", "own-server", "coding"];

const blank: Plan = {
  name: "", label: "", routes: [], monthly_tokens: 100000, requests_per_minute: 10,
  max_chat_chars: 20000, max_users: 5, max_servers: 0, tools: [],
  deep_research: false, research_runs_per_day: 3, research_searches: 2, research_pages: 5,
  research_seconds: 60, research_tokens: 2500,
  desktop_companion: false,
  companion_devices_limit: 5,
  plugin_bundles: false,
  plugins_limit: 8,
  skills: false,
  skills_limit: 20,
  skill_loads_per_day: 30,
  content_moderation: false,
  pwa_install: false,
  support_reports: false,
  client_api: false,
  client_api_daily: 1000,
  data_retention: false,
  localization: false,
  prompt_library: false,
  saved_prompts_limit: 30,
  answer_style: false,
  chat_library: false,
  account_security: false,
  live_turn_progress: false,
  display_models: false,
  display_auto_only: false,
  brain_knowledge: false,
  brain_prompt_tokens: 2048,
  brain_faq_route: null,
  approved_connectors: false, connector_calls_per_day: 30,
  data_analysis: false, analysis_runs_per_day: 5, analysis_seconds: 30,
  image_generation: false, generated_images_per_day: 5, image_cost_micros: 0,
  text_to_speech: false, spoken_answers_per_day: 20,
  speech_to_text: false, transcriptions_per_day: 20,
  scheduled_tasks: false, max_schedules: 3,
  live_project_checks: false, live_project_checks_per_day: 30,
  chat_sharing: false, share_links: 5, share_views_per_day: 100,
  artifacts: false, artifact_versions: 30,
  custom_instructions: false, chat_memory: false, memory_per_user: 20, memory_per_org: 100, web_tools: false, web_searches_per_day: 20, web_pages_per_day: 20,
  server_concurrency: 1, server_commands_per_hour: 20, server_timeout_seconds: 10, server_output_bytes: 65536,
  max_workspaces: 3, workspace_bytes: 2 * 1024 * 1024, workspace_idle_days: 7, workspace_concurrency: 1,
  attachment_file_bytes: 10 * 1024 ** 2,
  attachment_text_bytes: 1024 ** 2,
  attachment_files_per_message: 5,
  attachment_chat_bytes: 50 * 1024 ** 2,
  attachment_org_bytes: 250 * 1024 ** 2,
  attachment_uploads_per_hour: 30,
  attachment_memory_images: 5,
  attachment_memory_tokens: 32768,
};

export default function Plans() {
  const [scheduleCount, setScheduleCount] = useState(0);
  const [checkCount, setCheckCount] = useState(0);
  const [shareCount, setShareCount] = useState({ links: 0, views: 0 });
  const [artifactCount, setArtifactCount] = useState(0);
  const [savedMemoryCount, setSavedMemoryCount] = useState(0);
  const [instructionUsage, setInstructionUsage] = useState<{ org_id: number; accounts: number }[]>([]);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [routes, setRoutes] = useState<ModelRoute[]>([]);
  const [orgs, setOrgs] = useState<Usage["orgs"]>([]);
  const [entry, setEntry] = useState(blank);
  const [org, setOrg] = useState("");
  const [assignment, setAssignment] = useState("");
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    call<{ active: number }[]>("/admin/schedule-usage")
      .then((rows) => setScheduleCount(rows.reduce((sum, row) => sum + row.active, 0)))
      .catch((error) => setMessage(error.message));
    call<{ runs: number }[]>("/admin/live-project-usage")
      .then((rows) => setCheckCount(rows.reduce((sum, row) => sum + row.runs, 0)))
      .catch((error) => setMessage(error.message));
    call<{ links: number; views: number }[]>("/admin/share-usage")
      .then((rows) => setShareCount(rows.reduce((sum, row) => ({
        links: sum.links + row.links, views: sum.views + row.views,
      }), { links: 0, views: 0 })))
      .catch((error) => setMessage(error.message));
    call<{ versions: number }[]>("/admin/artifact-usage")
      .then((rows) => setArtifactCount(rows.reduce((sum, row) => sum + row.versions, 0)))
      .catch((error) => setMessage(error.message));
    api.memoryUsage().then((usage) => setSavedMemoryCount(usage.reduce((sum, org) => sum + org.items, 0)))
      .catch((error) => setMessage(error.message));
    Promise.all([api.plans(), api.modelRoutes(), api.usage(), api.instructionUsage()]).then(([plans, routes, usage, instructions]) => {
      setInstructionUsage(instructions);
      setPlans(plans);
      setRoutes(routes);
      setOrgs(usage.orgs.filter((org) => org.id !== 1));
    }).catch((error) => setMessage(error.message));
  }, []);

  function edit(plan: Plan) {
    setEntry(plan);
    setEditing(plan !== blank);
    setMessage("");
  }

  async function submit(event: FormEvent, action: () => Promise<void>) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      await action();
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function toggle(field: "routes" | "tools", value: string, checked: boolean) {
    setEntry({ ...entry, [field]: checked ? [...entry[field], value] : entry[field].filter((item) => item !== value) });
  }

  return <section className="model-settings">
    <h2>Plans</h2>
    <button className="btn" type="button" disabled={busy} onClick={() => edit(blank)}>Add plan</button>
    <ul>{plans.map((plan) => <li key={plan.name}>
      <button className="btn" type="button" disabled={busy} onClick={() => edit(plan)}>{plan.label}</button>
    </li>)}</ul>
    <form onSubmit={(event) => submit(event, async () => {
      const { name, ...fields } = entry;
      const saved = await api.savePlan(name, fields);
      setPlans((items) => [...items.filter((item) => item.name !== name), saved]);
      edit(saved);
      setMessage("Plan saved.");
    })}>
      <fieldset disabled={busy}>
        <legend>{editing ? "Edit plan" : "New plan"}</legend>
        <p><label>Plan ID <input required maxLength={64} pattern="[a-z0-9][a-z0-9_\-]*"
          readOnly={editing} value={entry.name} onChange={(event) => setEntry({ ...entry, name: event.target.value })} /></label></p>
        <p><label>Label <input required maxLength={80} value={entry.label}
          onChange={(event) => setEntry({ ...entry, label: event.target.value })} /></label></p>
        <fieldset><legend>Model routes</legend>
          {routes.map((route) => {
            const profile = "route:" + route.name;
            return <p key={profile}><label><input type="checkbox" checked={entry.routes.includes(profile)}
              onChange={(event) => toggle("routes", profile, event.target.checked)} /> {route.label}</label></p>;
          })}
        </fieldset>
        {limits.map(([field, label]) => <p key={field}><label>{label} <input type="number" required
          min={["max_servers", "max_workspaces", "web_searches_per_day", "web_pages_per_day"].includes(field) ? 0 : 1} value={entry[field]}
          onChange={(event) => setEntry({ ...entry, [field]: Number(event.target.value) })} /></label></p>)}
        <ResearchPlanControls plan={entry} update={setEntry} />
        <PaidMediaPlan plan={entry} update={setEntry} />
        <fieldset><legend>Tool entitlements</legend>
          <p><label><input type="checkbox" checked={entry.desktop_companion}
            onChange={(event) => setEntry({ ...entry, desktop_companion: event.target.checked })} /> Desktop companion pairing</label></p>
          {entry.desktop_companion && <p><label>Companion devices limit <input type="number" min={1} max={20}
            value={entry.companion_devices_limit} onChange={(event) => setEntry({ ...entry, companion_devices_limit: Number(event.target.value) })} /></label></p>}
          <p><label><input type="checkbox" checked={entry.plugin_bundles}
            onChange={(event) => setEntry({ ...entry, plugin_bundles: event.target.checked })} /> Reviewed plugin bundles</label></p>
          {entry.plugin_bundles && <p><label>Enabled bundles limit <input type="number" min={1} max={30}
            value={entry.plugins_limit} onChange={(event) => setEntry({ ...entry, plugins_limit: Number(event.target.value) })} /></label></p>}
          <p><label><input type="checkbox" checked={entry.skills}
            onChange={(event) => setEntry({ ...entry, skills: event.target.checked })} /> Approved organization skills</label></p>
          {entry.skills && <>
            <p><label>Skill version limit <input type="number" min={1} max={50} value={entry.skills_limit}
              onChange={(event) => setEntry({ ...entry, skills_limit: Number(event.target.value) })} /></label></p>
            <p><label>Daily skill loads <input type="number" min={1} max={500} value={entry.skill_loads_per_day}
              onChange={(event) => setEntry({ ...entry, skill_loads_per_day: Number(event.target.value) })} /></label></p>
          </>}
          <p><label><input type="checkbox" checked={entry.content_moderation}
            onChange={(event) => setEntry({ ...entry, content_moderation: event.target.checked })} /> Require content review</label></p>
          <p><label><input type="checkbox" checked={entry.pwa_install}
            onChange={(event) => setEntry({ ...entry, pwa_install: event.target.checked })} /> Installable web app</label></p>
          <p><label><input type="checkbox" checked={entry.support_reports}
            onChange={(event) => setEntry({ ...entry, support_reports: event.target.checked })} /> In-app support reports</label></p>
          <p><label><input type="checkbox" checked={entry.client_api}
            onChange={(event) => setEntry({ ...entry, client_api: event.target.checked })} /> Client chat API</label></p>
          {entry.client_api && <p><label>Client API daily quota <input type="number" min={1} max={10000}
            value={entry.client_api_daily} onChange={(event) => setEntry({ ...entry, client_api_daily: Number(event.target.value) })} /></label></p>}
          <p><label><input type="checkbox" checked={entry.data_retention}
            onChange={(event) => setEntry({ ...entry, data_retention: event.target.checked })} /> Organization chat retention</label></p>
          <p><label><input type="checkbox" checked={entry.localization}
            onChange={(event) => setEntry({ ...entry, localization: event.target.checked })} /> English and Bangla preferences</label></p>
          <p><label><input type="checkbox" checked={entry.prompt_library}
            onChange={(event) => setEntry({ ...entry, prompt_library: event.target.checked })} /> Prompt library</label></p>
          {entry.prompt_library && <p><label>Saved prompts limit <input type="number" min={1} max={100}
            value={entry.saved_prompts_limit} onChange={(event) => setEntry({ ...entry, saved_prompts_limit: Number(event.target.value) })} /></label></p>}
          <p><label><input type="checkbox" checked={entry.answer_style}
            onChange={(event) => setEntry({ ...entry, answer_style: event.target.checked })} /> TosAI answer style</label></p>
          <p><label><input type="checkbox" checked={entry.chat_library}
            onChange={(event) => setEntry({ ...entry, chat_library: event.target.checked })} /> Chat library</label></p>
          <p><label><input type="checkbox" checked={entry.account_security}
            onChange={(event) => setEntry({ ...entry, account_security: event.target.checked })} /> Account security enrollment</label></p>
          <p><label><input type="checkbox" checked={entry.live_turn_progress}
            onChange={(event) => setEntry({ ...entry, live_turn_progress: event.target.checked })} /> Live chat progress and Stop</label></p>
          <p><label><input type="checkbox" checked={entry.display_models}
            onChange={(event) => setEntry({ ...entry, display_models: event.target.checked })} /> Use display-model catalog</label></p>
          {entry.display_models && <p><label><input type="checkbox" checked={entry.display_auto_only}
            onChange={(event) => setEntry({ ...entry, display_auto_only: event.target.checked })} /> Auto only</label></p>}
          <p><label><input type="checkbox" checked={entry.brain_knowledge}
            onChange={(event) => setEntry({ ...entry, brain_knowledge: event.target.checked })} /> TosAI Brain knowledge</label></p>
          {entry.brain_knowledge && <>
            <p><label>Knowledge prompt token cap <input type="number" min={256} max={8192}
              value={entry.brain_prompt_tokens} onChange={(event) => setEntry({ ...entry, brain_prompt_tokens: Number(event.target.value) })} /></label></p>
            <p><label>Factual knowledge route <select value={entry.brain_faq_route ?? ""}
              onChange={(event) => setEntry({ ...entry, brain_faq_route: event.target.value || null })}>
              <option value="">Use selected chat route</option>
              {entry.routes.filter((route) => route.startsWith("route:")).map((route) => <option key={route} value={route}>{route}</option>)}
            </select></label></p>
          </>}
          <p><label><input type="checkbox" checked={entry.approved_connectors}
            onChange={(event) => setEntry({ ...entry, approved_connectors: event.target.checked })} /> Approved connectors</label></p>
          <p><label>Connector calls per day (UTC) <input type="number" min={1} max={1000} required
            value={entry.connector_calls_per_day}
            onChange={(event) => setEntry({ ...entry, connector_calls_per_day: Number(event.target.value) })} /></label></p>
          <p><label><input type="checkbox" checked={entry.scheduled_tasks}
            onChange={(event) => setEntry({ ...entry, scheduled_tasks: event.target.checked })} /> Scheduled tasks</label></p>
          <p><label>Schedules per organization <input type="number" min={1} max={100} required
            value={entry.max_schedules}
            onChange={(event) => setEntry({ ...entry, max_schedules: Number(event.target.value) })} /></label></p>
          <p>Active schedules: {scheduleCount}</p>
          <p><label><input type="checkbox" checked={entry.live_project_checks}
            onChange={(event) => setEntry({ ...entry, live_project_checks: event.target.checked })} /> Live project checks</label></p>
          <p><label>Live project checks per day (UTC) <input type="number" min={1} max={1000} required
            value={entry.live_project_checks_per_day}
            onChange={(event) => setEntry({ ...entry, live_project_checks_per_day: Number(event.target.value) })} /></label></p>
          <p>Live project checks today: {checkCount}</p>
          <p><label><input type="checkbox" checked={entry.chat_sharing}
            onChange={(event) => setEntry({ ...entry, chat_sharing: event.target.checked })} /> Chat sharing</label></p>
          <p><label>Share links per organization <input type="number" min={1} max={100} required value={entry.share_links}
            onChange={(event) => setEntry({ ...entry, share_links: Number(event.target.value) })} /></label></p>
          <p><label>Share views per day (UTC) <input type="number" min={1} max={10000} required value={entry.share_views_per_day}
            onChange={(event) => setEntry({ ...entry, share_views_per_day: Number(event.target.value) })} /></label></p>
          <p>Stored links {shareCount.links} · Views today {shareCount.views}</p>
          <p><label><input type="checkbox" checked={entry.artifacts}
            onChange={(event) => setEntry({ ...entry, artifacts: event.target.checked })} /> Artifacts</label></p>
          <p><label>Artifact versions per organization <input type="number" min={1} max={1000} required
            value={entry.artifact_versions}
            onChange={(event) => setEntry({ ...entry, artifact_versions: Number(event.target.value) })} /></label></p>
          <p>Stored artifact versions: {artifactCount}</p>
          <p><label><input type="checkbox" checked={entry.chat_memory}
            onChange={(event) => setEntry({ ...entry, chat_memory: event.target.checked })} /> Saved memory</label></p>
          <p><label>Memories per user <input type="number" min={1} max={100} required value={entry.memory_per_user}
            onChange={(event) => setEntry({ ...entry, memory_per_user: Number(event.target.value) })} /></label></p>
          <p><label>Memories per organization <input type="number" min={1} max={10000} required value={entry.memory_per_org}
            onChange={(event) => setEntry({ ...entry, memory_per_org: Number(event.target.value) })} /></label></p>
          <p>Saved memories: {savedMemoryCount}</p>
          <p><label><input type="checkbox" checked={entry.custom_instructions}
            onChange={(event) => setEntry({ ...entry, custom_instructions: event.target.checked })} /> Custom instructions</label></p>
          <p>Accounts with saved custom instructions: {instructionUsage.reduce((sum, item) => sum + item.accounts, 0)}</p>
          <p><label><input type="checkbox" checked={entry.web_tools}
            onChange={(event) => setEntry({ ...entry, web_tools: event.target.checked })} /> Web tools</label></p>
          {tools.map((tool) => <p key={tool}><label><input type="checkbox" checked={entry.tools.includes(tool)}
            onChange={(event) => toggle("tools", tool, event.target.checked)} /> {tool}</label></p>)}
        </fieldset>
        <button className="btn" disabled={!entry.routes.length}>Save plan</button>
      </fieldset>
    </form>
    <form onSubmit={(event) => submit(event, async () => {
      const saved = await api.assignPlan(Number(org), assignment);
      setOrgs((items) => items.map((item) => item.id === saved.org_id ? { ...item, plan: saved.plan } : item));
      setMessage("Plan assigned.");
    })}>
      <fieldset disabled={busy}>
        <legend>Assign a client plan</legend>
        <p><label>Organization <select required value={org} onChange={(event) => {
          setOrg(event.target.value);
          setAssignment(orgs.find((item) => item.id === Number(event.target.value))?.plan ?? "");
        }}>
          <option value="">Select organization</option>
          {orgs.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label></p>
        <p><label>Plan <select required value={assignment} onChange={(event) => setAssignment(event.target.value)}>
          <option value="">Select plan</option>
          {plans.map((plan) => <option key={plan.name} value={plan.name}>{plan.label}</option>)}
        </select></label></p>
        <button className="btn">Assign plan</button>
      </fieldset>
    </form>
    <p role="status">{message}</p>
  </section>;
}
