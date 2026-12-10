"use client";

import { useState } from "react";

export default function InstallApp() {
  const [message, setMessage] = useState("");
  return <section className="model-settings">
    <h2>Install TosAI</h2>
    <p>Add the app through your browser. Offline mode shows a reconnect screen and stores no chats or files.</p>
    <button type="button" className="btn" onClick={async () => {
      if (!("serviceWorker" in navigator)) { setMessage("Installation is unavailable in this browser."); return; }
      try {
        const registration = await navigator.serviceWorker.register("/tosai-sw.js");
        if (!registration) throw new Error("Registration unavailable");
        if (!document.querySelector('link[rel="manifest"]')) {
          const manifest = document.createElement("link");
          manifest.rel = "manifest";
          manifest.href = "/tosai.webmanifest";
          document.head.append(manifest);
        }
        setMessage("Ready. Use your browser menu to install TosAI.");
      } catch { setMessage("Could not prepare installation."); }
    }}>Prepare installation</button>
    <p role="status">{message}</p>
  </section>;
}
