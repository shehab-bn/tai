import { call } from "./api";

export type ArtifactKind = "document" | "code" | "html" | "svg" | "mermaid";
export type ArtifactDraft = { title: string; kind: ArtifactKind; source: string };
export type ArtifactVersion = Omit<ArtifactDraft, "source"> & { id: string; version: number };
export type ArtifactDetail = ArtifactDraft & { preview: string };

export function artifactProposal(reply: string): ArtifactDraft | undefined {
  const match = reply.match(/^\x60{3}artifact:(document|code|html|svg|mermaid)\r?\n([\s\S]+?)\r?\n\x60{3}[ \t]*$/m);
  if (!match || new TextEncoder().encode(match[2]).length > 65536) return;
  return { title: "Chat artifact", kind: match[1] as ArtifactKind, source: match[2] };
}

export function artifacts(sid: string) {
  const base = `/sessions/${encodeURIComponent(sid)}/artifacts`;
  const version = (item: ArtifactVersion) => `${base}/${encodeURIComponent(item.id)}/${item.version}`;
  return {
    list: () => call<ArtifactVersion[]>(base),
    read: (item: ArtifactVersion) => call<ArtifactDetail>(version(item)),
    save: (json: ArtifactDraft, id?: string) => call<ArtifactVersion>(
      id ? `${base}/${encodeURIComponent(id)}` : base, { method: "POST", json },
    ),
    download: (item: ArtifactVersion) => `/api${version(item)}?download=true`,
  };
}
