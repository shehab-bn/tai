import { isValidElement, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { externalUrl } from "../lib/external-url";

function CodeBlock({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const node = isValidElement<{ className?: string; children?: ReactNode }>(children) ? children.props : null;
  const label = node?.className?.match(/(?:^| )language-([\w+#.-]{1,32})(?: |$)/)?.[1] ?? "Code";
  const code = typeof node?.children === "string" ? node.children : "";
  return <div className="chat-code-block">
    {code && <div className="row"><span>{label}</span><button type="button" className="btn" onClick={() => {
      if (navigator.clipboard) void navigator.clipboard.writeText(code).then(() => setCopied(true)).catch(() => setCopied(false));
    }}>{copied ? "Copied" : "Copy code"}</button></div>}
    <pre>{children}</pre>
  </div>;
}

const codeComponents: Components = { pre: CodeBlock };
const webComponents: Components = {
  ...codeComponents,
  a({ href, children }) {
    const url = href && externalUrl(href);
    return url
      ? <a href={url.href} target="_blank" rel="noopener noreferrer">{children}</a>
      : <span>{children}</span>;
  },
};

export default function ChatMarkdown({ children, webDerived }: { children: string; webDerived?: boolean }) {
  return <ReactMarkdown remarkPlugins={[remarkGfm]} disallowedElements={["img"]}
    components={webDerived ? webComponents : codeComponents}>{children}</ReactMarkdown>;
}
