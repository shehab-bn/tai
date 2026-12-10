"use client";

import { useState } from "react";
import { forgetRepoToken } from "@/lib/api";

export default function RepoCredentials() {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  return <section className="model-settings">
    <h2>Repository credentials</h2>
    <p>Remove a saved repository token for your organization.</p>
    <form onSubmit={async (event) => {
      event.preventDefault();
      const url = String(new FormData(event.currentTarget).get("url"));
      setBusy(true);
      setNotice("");
      setError("");
      try {
        await forgetRepoToken(url);
        setNotice("Saved repository token forgotten.");
      } catch (error) {
        setError(error instanceof Error ? error.message : "Could not forget repository token.");
      } finally {
        setBusy(false);
      }
    }}>
      <fieldset disabled={busy}>
        <p><label>HTTPS repository URL <input name="url" type="url" required /></label></p>
        <button className="btn" type="submit">Forget token</button>
      </fieldset>
    </form>
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
