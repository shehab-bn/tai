"use client";

import type { Approval, Me } from "@/lib/api";
import ApprovalCard from "./ApprovalCard";

export default function Approvals({ me, pending }: { me: Me; pending: Approval[] }) {
  return (
    <div className="page">
      <div className="page-inner">
      <h1>Approvals</h1>
      <p className="muted">
        Changes TosAI wants to make. Each approval works once, for exactly the call shown, and expires after 10 minutes
        unanswered.
      </p>
      {pending.length ? (
        pending.map((a) => <ApprovalCard key={a.id} a={a} me={me} />)
      ) : (
        <div className="empty-box">Nothing waiting for approval.</div>
      )}
      </div>
    </div>
  );
}
