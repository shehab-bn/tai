"use client";

import { useState } from "react";
import { api, type Approval, type Me } from "@/lib/api";

const RANK: Record<string, number> = { read: 0, change: 1, destructive: 2 };

export function canApprove(me: Me, risk: string) {
  return (RANK[risk] ?? 9) <= (RANK[me.max_risk] ?? -1);
}

// The one place a human says yes or no. Shows the exact call, unabridged.
export default function ApprovalCard({ a, me }: { a: Approval; me: Me }) {
  const [state, setState] = useState<"idle" | "sending" | "sent" | "error">("idle");
  const [msg, setMsg] = useState("");
  const isEdit = a.tool === "code_apply_edit";
  const { command, content, diff, ...rest } = a.args as Record<string, unknown>;

  async function decide(approve: boolean) {
    setState("sending");
    try {
      await api.decide(a.id, approve);
      setState("sent");
      setMsg(approve ? "Approved" : "Declined");
    } catch (e) {
      setState("error");
      setMsg(e instanceof Error ? e.message : "failed");
    }
  }

  return (
    <div className={`approval risk-${a.risk}`}>
      <div className="approval-head">
        <span className="approval-title">{isEdit ? "Proposed file edit" : "TosAI wants to run"}</span>
        <code>{isEdit ? String(rest.path) : a.tool.replace(/^(infra|browser|media)_/, "")}</code>
        <span className={`pill risk-${a.risk}`}>{a.risk}</span>
      </div>
      {a.tool === "run_analysis" && typeof rest.code === "string" && <pre className="cmd">{rest.code}</pre>}
      {typeof command === "string" && <pre className="cmd">{command}</pre>}
      {typeof content === "string" && (
        <details open>
          <summary>File content ({content.length} chars)</summary>
          <pre className="cmd">{content}</pre>
        </details>
      )}
      {isEdit ? <pre className="cmd">{String(diff)}</pre> :
        <pre className="args">{JSON.stringify(a.tool === "run_analysis" ? { attachment_ids: rest.attachment_ids } :
          diff === undefined ? rest : { ...rest, diff }, null, 2)}</pre>}
      {a.tool === "cloud_server_diagnostic" && rest.operation === "service_restart" &&
        <p>Restarting this service may interrupt active connections or jobs.</p>}
      <p className="muted small">{a.reason}</p>
      {state === "sent" ? (
        <p className="small strong">{msg}</p>
      ) : canApprove(me, a.risk) ? (
        <div className="row">
          <button className="approve" disabled={state === "sending"} onClick={() => decide(true)}>
            {isEdit ? "Accept" : "Approve"}
          </button>
          <button className="decline" disabled={state === "sending"} onClick={() => decide(false)}>
            {isEdit ? "Reject" : "Decline"}
          </button>
          {state === "error" && <span className="error small">{msg}</span>}
        </div>
      ) : (
        <p className="muted small">Your role ({me.role}) can&apos;t approve {a.risk} actions.</p>
      )}
    </div>
  );
}
