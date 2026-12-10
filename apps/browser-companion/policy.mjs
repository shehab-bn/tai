const MAX_STEPS = 8;
const TTL = 120000;

export function publicOrigin(raw) {
  try {
    const url = new URL(raw);
    const host = url.hostname.replace(/\.$/, "").toLowerCase();
    if (url.protocol !== "https:" || url.username || url.password || url.port
        || !host.includes(".") || host.includes(":") || /^[0-9.]+$/.test(host)
        || /(^|\.)(localhost|local|internal|lan|home\.arpa)$/.test(host)) return null;
    return url.origin;
  } catch {
    return null;
  }
}

export function grant(tab, url, now) {
  const origin = publicOrigin(url);
  if (!origin || !Number.isInteger(tab) || tab < 0) throw new Error("This tab cannot be authorized.");
  return { tab, origin, expires: now + TTL, used: 0 };
}

export function admit(permission, action, { tab, url, now, confirmed }) {
  if (!permission || !confirmed || now >= permission.expires || permission.used >= MAX_STEPS
      || tab !== permission.tab || publicOrigin(url) !== permission.origin) throw new Error("Tab approval is unavailable.");
  if (!action || action.type !== "scroll" || Object.keys(action).length !== 2
      || !Number.isInteger(action.y) || Math.abs(action.y) > 500 || action.y === 0) {
    throw new Error("Only bounded scrolling is available.");
  }
  return { ...permission, used: permission.used + 1 };
}
