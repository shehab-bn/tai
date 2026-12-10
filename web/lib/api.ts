// Client for the TosAI HTTP API (proxied at /api by next.config.ts).
// Auth is an HttpOnly session cookie set by /auth/login; JavaScript never
// sees it. Every request carries X-TosAI: 1, which the API requires on
// cookie-authenticated writes (CSRF guard).

let requestReference: string | undefined;
export function lastRequestId() { return requestReference; }
export function clearRequestId() { requestReference = undefined; }

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function request(path: string, init?: RequestInit & { json?: unknown }): Promise<Response> {
  const headers = new Headers(init?.headers);
  headers.set("X-TosAI", "1");
  let body = init?.body;
  if (init?.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }
  const r = await fetch(`/api${path}`, { ...init, headers, body, cache: "no-store", credentials: "same-origin" });
  const reference = r.headers.get("X-Request-ID");
  if (reference && /^[a-f0-9]{32}$/.test(reference)) requestReference = reference;
  if (!r.ok) {
    let msg = r.statusText;
    try {
      msg = (await r.json()).detail ?? msg;
    } catch {}
    throw new ApiError(r.status, msg);
  }
  return r;
}

export async function call<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  return (await request(path, init)).json();
}

export type Me = { user: string; name: string; role: "viewer" | "operator" | "admin"; max_risk: string; org_id: number; platform_admin: boolean; staff_tools: boolean; live_turn_progress?: boolean; support_reports?: boolean; pwa_install?: boolean; prompt_library?: boolean; chat_library?: boolean; coding?: boolean; repo_import?: boolean; repo_credentials?: boolean; artifacts?: boolean; chat_sharing?: boolean; speech_to_text?: boolean; text_to_speech?: boolean; image_generation?: boolean; deep_research?: boolean; client_servers?: boolean; attachment_limits?: AttachmentLimits };
export type AttachmentLimits = Pick<Plan, "attachment_file_bytes" | "attachment_text_bytes" | "attachment_files_per_message">;
export type Attachment = { id: string; name: string; mime: string; kind: "image" | "pdf" | "text" | "dataset"; generated?: boolean; size: number };
export type Account = { id: number; email: string; name: string; role: Me["role"]; disabled: number; locked_until: number };
export type Project = { id: string; name: string; root: string | null };
export type SessionInfo = { project_id?: string; id: string; profile: string; busy: boolean; title: string };
export type ClientServer = { id: string; name: string; host: string; port: number; username: string };
export type ClientHostKey = { fingerprint: string; confirmed: boolean };
export type Server = { id: string; name: string; host: string; port: number; role: string };
export type Approval = { id: string; session: string; tool: string; args: Record<string, unknown>; risk: string; reason: string };
export type WebSources = { type: "web_sources"; operation: "web_search" | "fetch_page"; urls: string[] };
export type TurnStep = { type: "turn_step"; step: number; label: string; state: "running" | "done" | "failed"; elapsed_ms: number };
export type AgentEvent =
  | TurnStep
  | import("./research").ResearchEvent
  | { type: "image_generated"; attachment_ids: string[] }
  | { type: "analysis_completed"; attachment_ids: string[] }
  | { type: "project_check_started"; run: string }
  | { type: "project_check_terminal"; run: string; text: string }
  | { type: "project_check_finished"; run: string; status: string }
  | { type: "memory_proposal"; proposal: string }
  | WebSources
  | { type: "assistant" | "assistant_delta"; model: string; text: string; web_derived?: boolean; display_model?: boolean }
  | { type: "assistant_resumed" }
  | { type: "model_switched"; profile: string }
  | { type: "tool_call"; tool: string; args: Record<string, unknown> }
  | { type: "project_check_output" | "project_check_notice" | "attachment_notice" | "brain_notice" | "skill_notice"; text: string }
  | { type: "project_edit_applied" | "project_edit_undone"; change: string; path: string }
  | { type: "tool_result"; tool: string; error: boolean; preview: string }
  | ({ type: "approval_needed" } & Approval)
  | { type: "done"; text: string }
  | { type: "error"; text: string }
  | { type: "user"; text: string; attachment_ids?: string[] };
export type EventBatch = { events: AgentEvent[]; next: number; busy: boolean };
export type AuditRecord = { ts: number; event: string; actor: string; [k: string]: unknown };

export type Provider = {
  name: string; kind: string; base_url: string; enabled: boolean; key_hint: string | null;
  input_cost: number; output_cost: number; max_concurrent: number; health_model: string | null;
};
export type RouteStep = { provider: string; model: string; timeout: number; retries: number; tools: boolean; context_tokens: number; vision?: boolean; pdf_native?: boolean; max_images?: number };
export type ModelRoute = { name: string; label: string; enabled: boolean; steps: RouteStep[] };

export type Plan = import("./research").ResearchPlan & {
  name: string; label: string; routes: string[]; monthly_tokens: number; requests_per_minute: number;
  max_chat_chars: number; max_users: number; max_servers: number; tools: string[];
  desktop_companion: boolean;
  companion_devices_limit: number;
  plugin_bundles: boolean;
  plugins_limit: number;
  skills: boolean;
  skills_limit: number;
  skill_loads_per_day: number;
  content_moderation: boolean;
  pwa_install: boolean;
  support_reports: boolean;
  client_api: boolean;
  client_api_daily: number;
  data_retention: boolean;
  localization: boolean;
  prompt_library: boolean;
  saved_prompts_limit: number;
  answer_style: boolean;
  chat_library: boolean;
  account_security: boolean;
  live_turn_progress: boolean;
  display_models: boolean;
  display_auto_only: boolean;
  brain_knowledge: boolean;
  brain_prompt_tokens: number;
  brain_faq_route: string | null;
  approved_connectors: boolean; connector_calls_per_day: number;
  data_analysis: boolean; analysis_runs_per_day: number; analysis_seconds: number;
  image_generation: boolean; generated_images_per_day: number; image_cost_micros: number;
  text_to_speech: boolean; spoken_answers_per_day: number;
  speech_to_text: boolean; transcriptions_per_day: number;
  scheduled_tasks: boolean; max_schedules: number;
  live_project_checks: boolean; live_project_checks_per_day: number;
  chat_sharing: boolean; share_links: number; share_views_per_day: number;
  artifacts: boolean; artifact_versions: number;
  custom_instructions: boolean;
  chat_memory: boolean; memory_per_org: number; memory_per_user: number;
  web_tools: boolean; web_searches_per_day: number; web_pages_per_day: number;
  server_concurrency: number; server_commands_per_hour: number; server_timeout_seconds: number; server_output_bytes: number;
  max_workspaces: number; workspace_bytes: number; workspace_idle_days: number; workspace_concurrency: number;
  attachment_file_bytes: number;
  attachment_text_bytes: number;
  attachment_files_per_message: number;
  attachment_chat_bytes: number;
  attachment_org_bytes: number;
  attachment_uploads_per_hour: number;
  attachment_memory_images: number;
  attachment_memory_tokens: number;
};
export type Usage = {
  orgs: { id: number; name: string; plan: string | null; budget: number | null }[];
  rows: { org_id: number; route: string; day: string; provider: string; input_tokens: number; output_tokens: number; cost: number | null }[];
};

export function forgetRepoToken(url: string) {
  return request("/repo-credentials/token", { method: "DELETE", json: { url } });
}

export function codingWorkspace(sid: string) {
  const base = `/sessions/${encodeURIComponent(sid)}/workspace`;
  const file = (path: string) => `${base}/file?path=${encodeURIComponent(path)}`;
  return {
    create: () => request(base, { method: "PUT" }),
    list: () => call<{ path: string; bytes: number }[]>(base),
    read: async (path: string) => new TextDecoder("utf-8", { fatal: true, ignoreBOM: true })
      .decode(await (await request(file(path))).arrayBuffer()),
    write: (path: string, body: string) => request(file(path), { method: "PUT", body }),
    remove: (path: string) => request(file(path), { method: "DELETE" }),
    diff: (path: string) => call<{ diff: string; binary: boolean }>(`${base}/diff?path=${encodeURIComponent(path)}`),
    upload: (body: File) => request(`${base}/archive`, { method: "PUT", body }),
    importRepo: (url: string, branch: string, token: string) =>
      request(`${base}/repo`, { method: "POST", json: { url, branch, token: token || null } }),
    download: `/api${base}/archive`,
  };
}

export function chatAttachments(sid: string) {
  const path = `/sessions/${encodeURIComponent(sid)}/attachments`;
  const file = (id: string) => `${path}/${encodeURIComponent(id)}`;
  return {
    list: (ids: string[], signal: AbortSignal) =>
      call<Attachment[]>(`${path}?${new URLSearchParams(ids.map((id) => ["ids", id]))}`, { signal }),
    preview: (id: string, signal: AbortSignal) =>
      call<{ rows?: string[][]; text?: string }>(`${file(id)}?preview=1`, { signal }),
    download: (id: string) => `/api${file(id)}`,
    remove: (id: string) => request(file(id), { method: "DELETE" }),
    upload: (files: File[], progress: (percent: number) => void) =>
      new Promise<Attachment[]>((resolve, reject) => {
        const body = new FormData();
        files.forEach((item) => body.append("files", item));
        const xhr = new XMLHttpRequest();
        xhr.open("POST", `/api${path}`);
        xhr.setRequestHeader("X-TosAI", "1");
        xhr.responseType = "json";
        xhr.timeout = 120_000;
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable) progress(Math.floor(100 * event.loaded / event.total));
        };
        xhr.onload = () => {
          if (xhr.status === 201 && Array.isArray(xhr.response)) resolve(xhr.response);
          else reject(new ApiError(xhr.status, typeof xhr.response?.detail === "string"
            ? xhr.response.detail : "Attachment upload failed."));
        };
        xhr.onerror = () => reject(new Error("Couldn't reach TosAI. Try uploading again."));
        xhr.ontimeout = () => reject(new Error("Attachment upload timed out."));
        xhr.send(body);
      }),
  };
}

export type Instructions = { enabled: boolean; about: string; style: string };

export const api = {
  memory: () => call<{ allowed: boolean; items: { id: string; text: string }[] }>("/settings/memory"),
  editMemory: (id: string, text: string) =>
    call<{ id: string; text: string }>(`/settings/memory/${encodeURIComponent(id)}`, { method: "PUT", json: { text } }),
  deleteMemory: (id: string) => call(`/settings/memory/${encodeURIComponent(id)}`, { method: "DELETE" }),
  forgetMemory: () => call<{ deleted: number }>("/settings/memory", { method: "DELETE" }),
  memoryUsage: () => call<{ org_id: number; items: number }[]>("/admin/memory-usage"),
  memoryProposal: (sid: string, id: string) =>
    call<{ text: string }>(`/sessions/${encodeURIComponent(sid)}/memory-proposals/${encodeURIComponent(id)}`),
  decideMemory: (sid: string, id: string, save: boolean) =>
    call(`/sessions/${encodeURIComponent(sid)}/memory-proposals/${encodeURIComponent(id)}`, { method: "POST", json: { save } }),
  instructions: () => call<Instructions & { allowed: boolean }>("/settings/custom-instructions"),
  saveInstructions: (json: Instructions) =>
    call<Instructions>("/settings/custom-instructions", { method: "PUT", json }),
  instructionUsage: () => call<{ org_id: number; accounts: number }[]>("/admin/custom-instructions-usage"),
  webUsage: () => call<{ search: number; page: number }>("/admin/web-usage"),
  webSearchProviders: () => call<{ order: string; gemini_configured: boolean }>("/admin/web-search/providers"),
  saveWebSearchProviders: (order: string, gemini_key?: string) =>
    call<{ order: string; gemini_configured: boolean }>("/admin/web-search/providers", {
      method: "PUT", json: { order, gemini_key },
    }),
  webSearchStatus: () => call<{ configured: boolean }>("/admin/web-search"),
  saveWebSearchKey: (api_key: string) =>
    call<{ configured: boolean }>("/admin/web-search", { method: "PUT", json: { api_key } }),
  plans: () => call<Plan[]>("/admin/plans"),
  savePlan: (name: string, json: Omit<Plan, "name">) =>
    call<Plan>(`/admin/plans/${encodeURIComponent(name)}`, { method: "PUT", json }),
  assignPlan: (org: number, plan: string) =>
    call<{ org_id: number; plan: string }>(`/admin/orgs/${org}/plan`, { method: "PUT", json: { plan } }),
  usage: () => call<Usage>("/admin/usage"),
  login: (email: string, password: string, otp?: string) => call<Me>("/auth/login", { method: "POST", json: { email, password, otp } }),
  logout: () => call("/auth/logout", { method: "POST" }),
  me: () => call<Me>("/me"),
  providers: () => call<Provider[]>("/admin/providers"),
  saveProvider: (name: string, json: Omit<Provider, "name" | "key_hint"> & { api_key?: string }) =>
    call<Provider>(`/admin/providers/${encodeURIComponent(name)}`, { method: "PUT", json }),
  testProvider: (name: string, model: string) =>
    call<{ model: string }>(`/admin/providers/${encodeURIComponent(name)}/test`, { method: "POST", json: { model } }),
  dryRunRoute: (name: string) =>
    call<{ model: string }>(`/admin/routes/${encodeURIComponent(name)}/dry-run`, { method: "POST" }),
  modelRoutes: () => call<ModelRoute[]>("/admin/routes"),
  saveModelRoute: (name: string, json: Omit<ModelRoute, "name">) =>
    call<ModelRoute>(`/admin/routes/${encodeURIComponent(name)}`, { method: "PUT", json }),
  availableRoutes: () => call<{ profile: string; label: string; vision?: boolean; chat_only?: boolean }[]>("/model-routes"),
  sessions: () => call<SessionInfo[]>("/sessions"),
  projects: () => call<Project[]>("/projects"),
  projectFolders: (path?: string) => call<string[]>(path ? `/projects/folders?path=${encodeURIComponent(path)}` : "/projects/folders"),
  createProject: (name: string, root?: string) => call<Project>("/projects", { method: "POST", json: { name, root } }),
  newSession: (profile = "default", project_id?: string) =>
    call<{ id: string }>("/sessions", { method: "POST", json: { profile, project_id } }),
  send: (sid: string, text: string, profile?: string, code_mode?: boolean, attachment_ids?: string[]) => call(`/sessions/${sid}/messages`, { method: "POST", json: { text, profile, code_mode, attachment_ids } }),
  stopTurn: (sid: string) => call<{ stopping: boolean }>(`/sessions/${encodeURIComponent(sid)}/stop`, { method: "POST" }),
  stream: (sid: string, after: number) =>
    new EventSource(`/api/sessions/${sid}/stream?after=${after}`),
  approvals: () => call<Approval[]>("/approvals"),
  projectTree: (sid: string, path: string) => call<{ entries: string[] }>(
    `/sessions/${encodeURIComponent(sid)}/project-files?path=${encodeURIComponent(path)}`,
  ),
  projectFile: (sid: string, path: string, start = 1) => call<{ content: string; next_line?: number }>(
    `/sessions/${encodeURIComponent(sid)}/project-files?view=file&path=${encodeURIComponent(path)}&start=${start}`,
  ),
  undoProjectEdit: (sid: string, id: string) => request(
    `/sessions/${encodeURIComponent(sid)}/project-edits/${encodeURIComponent(id)}/undo`, { method: "POST" },
  ),
  decide: (id: string, approve: boolean) => call(`/approvals/${id}`, { method: "POST", json: { approve } }),
  clientServers: () => call<ClientServer[]>("/client/servers"),
  addClientServer: (json: Omit<ClientServer, "id"> & { authorized: boolean }) =>
    call<ClientServer>("/client/servers", { method: "POST", json }),
  removeClientServer: (id: string) => call<{ ok: boolean }>(`/client/servers/${id}`, { method: "DELETE" }),
  clientRestartServices: (id: string) =>
    call<{ services: string[] }>(`/client/servers/${encodeURIComponent(id)}/restart-services`),
  setClientRestartServices: (id: string, services: string[]) =>
    call<{ services: string[] }>(`/client/servers/${encodeURIComponent(id)}/restart-services`, {
      method: "PUT", json: { services },
    }),
  discoverClientHostKey: (id: string) =>
    call<ClientHostKey>(`/client/servers/${encodeURIComponent(id)}/host-key/discover`, { method: "POST" }),
  confirmClientHostKey: (id: string, fingerprint: string) =>
    call<ClientHostKey>(`/client/servers/${encodeURIComponent(id)}/host-key/confirm`, {
      method: "POST", json: { fingerprint },
    }),
  servers: () => call<Server[]>("/servers"),
  audit: (n = 200, filters = "") => call<{ chain_ok: boolean; message: string; records: AuditRecord[] }>(`/audit?n=${n}&${filters}`),
  users: () => call<Account[]>("/users"),
  addUser: (json: { email: string; name: string; role: string; password: string }) =>
    call("/users", { method: "POST", json }),
  changeUserRole: (email: string, role: string) =>
    call("/users/role", { method: "POST", json: { email, role } }),
  setUserDisabled: (email: string, disabled: boolean) =>
    call("/users/disable", { method: "POST", json: { email, disabled } }),
  resetUserPassword: (email: string, password: string) =>
    call("/users/password", { method: "POST", json: { email, password } }),
  check: (command: string) => call<{ risk: string; reason: string }>("/policy/check", { method: "POST", json: { command } }),
};
