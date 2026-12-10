"use client";

import Link from "next/link";
import { useState } from "react";
import { api, ApiError, type Me } from "@/lib/api";
import { Mark } from "./Icons";

export default function Login({ onIn }: { onIn: (m: Me) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      onIn(await api.login(email.trim(), password, otp.trim() || undefined));
    } catch (e) {
      setPassword("");
      setOtp("");
      setErr(e instanceof ApiError ? e.message : "Can't reach TosAI. Is the API running?");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <div className="login-inner">
        <Mark size={44} />
        <h1 className="serif login-title">Your servers, handled.</h1>
        <p className="muted">Sign in to TosAI, the Toshost operations agent.</p>
        <form onSubmit={submit} className="login-form">
          <label>
            <span>Email</span>
            <input type="email" autoFocus autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@toshost.com" />
          </label>
          <label>
            <span>Password</span>
            <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          <details>
            <summary>Use a verification or recovery code</summary>
            <label><span>Code</span><input autoComplete="one-time-code" maxLength={22}
              value={otp} onChange={(e) => setOtp(e.target.value)} /></label>
          </details>
          {err && <p className="error" role="alert">{err}</p>}
          <button className="btn-dark" disabled={!email.trim() || !password || busy}>
            {busy ? "Signing in…" : "Continue"}
          </button>
        </form>
        <p className="muted small"><Link href="/about/signup">Request an account</Link> · <Link href="/about/product">About TosAI</Link></p>
      </div>
    </div>
  );
}
