"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

type Retention = { enabled: boolean; days: 30 | 90 | 365 | null };

export default function DataRights({ admin }: { admin: boolean }) {
  const [config, setConfig] = useState<Retention>();
  const [notice, setNotice] = useState("");
  const path = "/settings/data/retention";
  useEffect(() => {
    if (admin) void call<Retention>(path).then(setConfig).catch(() => {});
  }, [admin]);
  return <section className="page"><div className="page-inner model-settings">
    <h2>Chat data</h2>
    <a href="/api/settings/data/export" download>Download your chat transcripts</a>
    {config && (config.enabled || config.days !== null) && <form onSubmit={async (event) => {
      event.preventDefault();
      const value = new FormData(event.currentTarget).get("days");
      if (value && !window.confirm("Apply automatic cleanup to idle chats in this organization?")) return;
      try {
        const saved = await call<Pick<Retention, "days">>(path, { method: "PUT", json: { days: value ? Number(value) : null } });
        setConfig({ ...config, days: saved.days });
        setNotice("Chat retention saved.");
      } catch { setNotice("Could not save chat retention."); }
    }}>
      <label>Retain idle chats for <select name="days" defaultValue={config.days ?? ""}>
        <option value="">Keep indefinitely</option>
        {[30, 90, 365].map((days) => <option key={days} value={days} disabled={!config.enabled}>{days} days</option>)}
      </select></label>{" "}
      <button type="submit" className="btn">Save retention</button>
    </form>}
    {notice && <p role="status">{notice}</p>}
  </div></section>;
}
