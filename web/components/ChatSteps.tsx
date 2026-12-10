"use client";

import { useState } from "react";
import type { Step } from "@/lib/chat-events";
import { IconChevron, IconTerminal } from "./Icons";

export default function ChatSteps({ steps }: { steps: Step[] }) {
  const [open, setOpen] = useState(false);
  const ran = steps.filter((s) => !s.asked);
  const label = ran.length === 1 ? `Used ${ran[0].tool}` : `Used ${ran.length} tools`;
  return (
    <div className="steps">
      <button className="steps-toggle" onClick={() => setOpen(!open)}>
        <IconTerminal size={15} />
        <span>{ran.length ? label : "Asked for approval"}</span>
        <span className={open ? "chev open" : "chev"}>
          <IconChevron size={14} />
        </span>
      </button>
      {open && (
        <div className="steps-body">
          {steps.map((s, i) => (
            <div key={i} className="step">
              <div className="step-head">
                <code>{s.tool}</code>
                {s.detail && <span className="step-detail">{s.detail}</span>}
                {s.asked && <span className={`pill risk-${s.asked}`}>approval · {s.asked}</span>}
                {s.error && <span className="pill risk-denied">error</span>}
              </div>
              {s.result && <pre>{s.result}</pre>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
