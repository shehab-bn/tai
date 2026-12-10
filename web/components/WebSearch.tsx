"use client";

import { useEffect, useState } from "react";
import { api } from "../lib/api";

export default function WebSearch() {
  const [order, setOrder] = useState("brave");
  const [geminiConfigured, setGeminiConfigured] = useState(false);
  const [configured, setConfigured] = useState(false);
  const [usage, setUsage] = useState<{ search: number; page: number }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api.webSearchStatus(), api.webUsage(), api.webSearchProviders()]).then(([status, counts, providers]) => {
      setConfigured(status.configured);
      setUsage(counts);
      setOrder(providers.order);
      setGeminiConfigured(providers.gemini_configured);
    })
      .catch((failure) => setError(failure.message));
  }, []);

  return <section className="model-settings">
    <h2>Web tools</h2>
    <p>Use the Web tools toggle in Plans to set eligibility. Chat access requires verified egress.</p>
    {usage && <p>Today (UTC) · Searches {usage.search} · Pages {usage.page}</p>}
    <p role="status">{configured ? "API key saved." : "Search key is not configured."}</p>
    <form onSubmit={async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      setBusy(true);
      setError("");
      try {
        await api.saveWebSearchKey(String(new FormData(form).get("api_key")));
        form.reset();
        setConfigured(true);
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : "Could not save the key.");
      } finally {
        setBusy(false);
      }
    }}>
      <label>API key <input name="api_key" type="password" autoComplete="off" required maxLength={512} /></label>
      <button className="btn" disabled={busy}>Save key</button>
    </form>
    <form onSubmit={async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const key = String(new FormData(form).get("gemini_key") ?? "");
      setBusy(true);
      setError("");
      try {
        const result = await api.saveWebSearchProviders(order, key || undefined);
        setGeminiConfigured(result.gemini_configured);
        form.reset();
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : "Could not save search settings.");
      } finally {
        setBusy(false);
      }
    }}>
      <fieldset disabled={busy}>
        <legend>Search provider order</legend>
        <label>Order <select value={order} onChange={(event) => setOrder(event.target.value)}>
          <option value="brave">Brave only</option>
          <option value="gemini_first">Gemini grounding, then Brave</option>
        </select></label>
        <p role="status">{geminiConfigured ? "Gemini key saved." : "Gemini key is not configured."}</p>
        <label>Gemini API key <input name="gemini_key" type="password" autoComplete="off" maxLength={512} /></label>
        <button className="btn" type="submit">Save provider settings</button>
      </fieldset>
    </form>
    {error && <p role="alert">{error}</p>}
  </section>;
}
