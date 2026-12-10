import { admit, grant } from "./policy.mjs";

const origin = chrome.runtime.getURL("");
let revision = 0;
let active = null;
let serial = Promise.resolve();

async function banner(tab, visible, expected) {
  await chrome.scripting.executeScript({
    target: { tabId: tab },
    func(show, expectedOrigin) {
      if (location.origin !== expectedOrigin) return;
      document.getElementById("tosai-local-companion-banner")?.remove();
      if (!show) return;
      const notice = document.createElement("output");
      notice.id = "tosai-local-companion-banner";
      notice.textContent = "TosAI is controlling this tab · Alt+Shift+X to stop";
      Object.assign(notice.style, { position: "fixed", zIndex: "2147483647", top: "0", left: "0",
        right: "0", color: "white", background: "#151b2b", padding: "8px", textAlign: "center" });
      document.documentElement.append(notice);
      setTimeout(() => notice.remove(), 120000);
    },
    args: [visible, expected],
  });
}

function stop() {
  revision += 1;
  const prior = active;
  active = null;
  if (prior) {
    void chrome.action.setBadgeText({ text: "", tabId: prior.tab }).catch(() => {});
    void banner(prior.tab, false, prior.origin).catch(() => {});
  }
}

chrome.commands.onCommand.addListener((name) => { if (name === "stop-tosai") stop(); });
chrome.tabs.onRemoved.addListener((tab) => { if (active?.tab === tab) stop(); });
chrome.tabs.onUpdated.addListener((tab, change) => {
  if (active?.tab === tab && (change.status === "loading" || change.url)) stop();
});

async function dispatch(message, expected) {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (expected !== revision) throw new Error("Control was stopped.");
  if (message.type === "grant") {
    if (active) throw new Error("Stop the previous tab first.");
    const permission = grant(tab.id, tab.url, Date.now());
    await banner(tab.id, true, permission.origin);
    if (expected !== revision) {
      await banner(tab.id, false, permission.origin).catch(() => {});
      throw new Error("Control was stopped.");
    }
    active = permission;
    void chrome.action.setBadgeText({ text: "ON", tabId: permission.tab }).catch(() => {});
    setTimeout(() => { if (active?.expires === permission.expires) stop(); }, Math.max(0, permission.expires - Date.now()));
    return;
  }
  if (message.type !== "scroll") throw new Error("Unsupported action.");
  const permission = admit(active, { type: "scroll", y: message.y },
    { tab: tab.id, url: tab.url, now: Date.now(), confirmed: message.confirmed === true });
  active = permission;
  if (expected !== revision) throw new Error("Control was stopped.");
  await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func(y, expectedOrigin) {
      if (location.origin !== expectedOrigin || !document.getElementById("tosai-local-companion-banner")) return;
      window.scrollBy(0, y);
    },
    args: [message.y, permission.origin],
  });
}

chrome.runtime.onMessage.addListener((message, sender, send) => {
  if (sender.id !== chrome.runtime.id || sender.url !== origin + "popup.html") return false;
  if (message.type === "stop") {
    stop();
    send({ ok: true });
    return false;
  }
  const expected = revision;
  serial = serial.then(() => dispatch(message, expected))
    .then(() => send({ ok: true }), (failure) => send({ ok: false, detail: failure.message }));
  return true;
});
