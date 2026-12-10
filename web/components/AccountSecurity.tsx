"use client";

import { useEffect, useState } from "react";
import { useLocale } from "@/lib/i18n";
import { call } from "@/lib/api";

type Security = { enabled: boolean; mfa: boolean; history: number[];
  sessions: { current: boolean; created: number; expires: number; last_active: number }[] };
const path = "/settings/security";

export default function AccountSecurity() {
  const { format } = useLocale();
  const date = (seconds: number) => format.date.format(seconds * 1000);
  const [status, setStatus] = useState<Security>();
  const [seed, setSeed] = useState("");
  const [codes, setCodes] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  async function refresh() { setStatus(await call<Security>(path)); }
  useEffect(() => { void refresh().catch(() => {}); }, []);

  async function perform(action: () => Promise<void>) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Account security request failed."); }
    finally { setBusy(false); }
  }

  if (!status) return null;
  return <section className="page"><div className="page-inner">
    <h2>Account security</h2>
    <p>{status.mfa ? "Two-factor authentication is enabled." : "Two-factor authentication is off."}</p>
    {status.enabled && !status.mfa && <form onSubmit={(event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const fields = new FormData(form);
      const password = fields.get("password");
      const otp = fields.get("otp");
      form.reset();
      void perform(async () => {
        if (!seed) {
          setSeed((await call<{ seed: string }>(path + "/mfa/start", { method: "POST", json: { password } })).seed);
        } else {
          setCodes((await call<{ recovery_codes: string[] }>(path + "/mfa/confirm", {
            method: "POST", json: { password, otp },
          })).recovery_codes);
          setSeed("");
          await refresh();
        }
      });
    }}>
      <fieldset disabled={busy}>
        <legend>Set up an authenticator</legend>
        {seed && <p>Enter this setup key in your authenticator app <code>{seed}</code></p>}
        <label>Current password <input name="password" type="password" autoComplete="current-password" maxLength={1024} required /></label>{" "}
        {seed && <label>Authenticator code <input name="otp" autoComplete="one-time-code" maxLength={6} inputMode="numeric" required /></label>}{" "}
        <button type="submit" className="btn">{seed ? "Verify code and enable" : "Generate setup key"}</button>
      </fieldset>
    </form>}
    {codes.length > 0 && <section aria-label="Recovery codes">
      <p>Save these one-time recovery codes. TosAI shows them once.</p>
      <ul>{codes.map((code) => <li key={code}><code>{code}</code></li>)}</ul>
      <button type="button" className="btn" onClick={() => setCodes([])}>Hide codes</button>
    </section>}
    <h3>Active sessions</h3>
    <ul>{status.sessions.map((session, index) =>
      <li key={index}>{session.current ? "This session" : "Other session"} · active {date(session.last_active)}</li>)}</ul>
    <button type="button" className="btn" disabled={busy || status.sessions.length < 2}
      onClick={() => void perform(async () => {
        await call(path + "/revoke-other-sessions", { method: "POST" });
        await refresh(); setNotice("Other sessions signed out.");
      })}>Sign out other sessions</button>
    {status.history.length > 0 && <details><summary>Recent successful sign-ins</summary>
      <ul>{status.history.map((time, index) => <li key={index}>{date(time)}</li>)}</ul>
    </details>}
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
  </div></section>;
}
