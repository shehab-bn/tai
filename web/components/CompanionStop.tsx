"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

export default function CompanionStop() {
  const [stopped, setStopped] = useState<boolean>();
  const [error, setError] = useState("");
  const path = "/admin/companion/stop";
  useEffect(() => {
    void call<{ stopped: boolean }>(path).then((response) => setStopped(response.stopped)).catch(() => {});
  }, []);
  if (stopped === undefined) return null;
  return <section className="model-settings">
    <h2>Desktop companion</h2>
    <button className="btn" type="button" onClick={async () => {
      if (!stopped && !window.confirm("Revoke all companion devices and unclaimed pairing codes?")) return;
      setError("");
      try {
        const result = await call<{ stopped: boolean }>(path, { method: "PUT", json: { stop: !stopped } });
        setStopped(result.stopped);
      } catch { setError("Could not update companion pairing."); }
    }}>{stopped ? "Resume companion pairing" : "Stop and revoke companion pairing"}</button>
    {error && <p role="alert">{error}</p>}
  </section>;
}
