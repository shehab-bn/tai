export function externalUrl(value: string): URL | undefined {
  try {
    const url = new URL(value);
    const host = url.hostname.replace(/\.$/, "");
    // DNS names can resolve differently on the user's network. Exclude obvious
    // local names and all address literals, including browser-normalized IPv4.
    if (!host.includes(".") || host.startsWith("[") || /^\d+(\.\d+){3}$/.test(host)
      || /\.(localhost|local|internal|lan|home|test|invalid)$/.test(host)
      || host.endsWith(".home.arpa")) return undefined;
    return url.protocol === "https:" && !url.username && !url.password && !url.port ? url : undefined;
  } catch {
    return undefined;
  }
}
