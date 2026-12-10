"use client";

import { useState } from "react";
import { shares } from "@/lib/chat-shares";

export default function ShareChat({ sid, disabled }: { sid: string; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  return <section aria-label="Share current chat">
    <button className="btn" type="button" aria-expanded={open} disabled={disabled}
      onClick={() => setOpen(!open)}>Share chat</button>
    {open && <form onSubmit={async (event) => {
      event.preventDefault();
      const options = new FormData(event.currentTarget);
      setBusy(true);
      setError("");
      setUrl("");
      try {
        const days = Number(options.get("days"));
        const { token } = await shares.create(sid, {
          days: days > 0 ? days : null, images: options.has("images"), downloads: options.has("downloads"),
        });
        setUrl(`${window.location.origin}/share#${token}`);
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : "Could not create share.");
      } finally {
        setBusy(false);
      }
    }}>
      <p>Anyone with the link can see this snapshot. New messages stay private.</p>
      <p><label>Link expiry <select name="days" defaultValue="7">
        <option value="1">One day</option><option value="7">One week</option>
        <option value="30">30 days</option><option value="0">Until revoked</option>
      </select></label></p>
      <p><label><input type="checkbox" name="images" /> Include images</label></p>
      <p><label><input type="checkbox" name="downloads" /> Include image and text downloads</label></p>
      <button className="btn" disabled={busy || disabled}>Create public snapshot</button>
      {url && <p role="status"><label>Public link <input readOnly value={url} onFocus={(event) => event.target.select()} /></label></p>}
    </form>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
