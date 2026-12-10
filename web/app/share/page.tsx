"use client";

import { useEffect, useState } from "react";
import { sharedImage, sharedToken, type SharedFile, type SharedMessage } from "@/lib/chat-shares";

function save(file: SharedFile) {
  const bytes = Uint8Array.from(atob(file.base64), (letter) => letter.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], { type: "application/octet-stream" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = file.name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function PublicChat() {
  const [messages, setMessages] = useState<SharedMessage[]>();
  const [error, setError] = useState("");

  useEffect(() => {
    const token = sharedToken(location.hash);
    if (!token) { setError("Shared chat unavailable."); return; }
    const abort = new AbortController();
    fetch("/api/public/chat-share", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }), cache: "no-store", credentials: "omit",
      referrerPolicy: "no-referrer", signal: abort.signal,
    }).then(async (response) => {
      if (response.status === 429) throw new Error("Shared chat view limit reached.");
      if (!response.ok) throw new Error("Shared chat unavailable.");
      const data = await response.json() as { messages: SharedMessage[] };
      if (!abort.signal.aborted) setMessages(data.messages);
    }).catch((failure) => {
      if (!abort.signal.aborted) setError(failure.message);
    });
    return () => abort.abort();
  }, []);

  return <main className="page"><div className="page-inner">
    <h1>Shared TosAI chat</h1>
    {error ? <p role="alert">{error}</p> : !messages && <p role="status">Loading shared chat…</p>}
    {messages?.length === 0 && <p>This shared chat has no messages.</p>}
    {messages?.map((message, index) => <section key={index}>
      <h2>{message.role === "user" ? "User" : "TosAI"}</h2>
      <p className="shared-text">{message.text}</p>
      {message.files.map((file, position) => {
        const src = sharedImage(file);
        return <div key={position}>
          {src && <img className="shared-image" src={src} alt={file.name} />}
          {file.download && <button className="btn" type="button" onClick={() => save(file)}>Download {file.name}</button>}
        </div>;
      })}
    </section>)}
  </div></main>;
}
