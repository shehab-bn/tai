import type { WebSources } from "../lib/api";

import { externalUrl } from "../lib/external-url";

export function externalSources(urls: string[]): URL[] {
  return [...new Set(urls)].flatMap((value) => externalUrl(value) ?? []).slice(0, 5);
}

export default function WebSourceChips({ steps }: { steps: WebSources[] }) {
  return steps.map((step, index) => {
    const sources = externalSources(step.urls);
    if (!sources.length) return null;
    return <div key={index} className="web-source-step">
      <span className="muted small">{step.operation === "web_search" ? "Searched the web" : "Read page"}</span>
      {sources.map((url) => <a key={url.href} className="btn small" href={url.href}
        target="_blank" rel="noopener noreferrer" title="Opens using your browser’s network" aria-label={`External source: ${url.href}`}>
        {url.hostname} · External
      </a>)}
    </div>;
  });
}
