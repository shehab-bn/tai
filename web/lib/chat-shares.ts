import { call } from "./api";

export type SharedFile = { name: string; mime: string; inline: boolean; download: boolean; base64: string };
export type SharedMessage = { role: "user" | "assistant"; text: string; files: SharedFile[] };
type SharedLink = { id: string; chat_id: string; title: string; expires: number | null };

export const shares = {
  list: () => call<SharedLink[]>("/settings/shares"),
  revoke: (id: string) => call(`/settings/shares/${encodeURIComponent(id)}`, { method: "DELETE" }),
  create: (sid: string, json: { days: number | null; images: boolean; downloads: boolean }) =>
    call<{ token: string }>(`/sessions/${encodeURIComponent(sid)}/shares`, { method: "POST", json }),
};

export function sharedToken(hash: string): string | undefined {
  const candidate = hash.slice(1);
  return /^[A-Za-z0-9_-]{43}$/.test(candidate) ? candidate : undefined;
}

export function sharedImage(file: SharedFile): string | undefined {
  return file.inline && /^(image\/(?:png|jpeg|webp|gif))$/.test(file.mime) && /^[A-Za-z0-9+/]+={0,2}$/.test(file.base64)
    ? `data:${file.mime};base64,${file.base64}` : undefined;
}
