import Link from "next/link";
import { notFound } from "next/navigation";

const pages = {
  product: {
    title: "TosAI",
    text: "Chat with managed AI models, work on coding projects, and review proposed changes before applying them. Features depend on your organization's plan and the deployment configuration.",
  },
  pricing: {
    title: "Plans and pricing",
    text: "Public prices are pending. Your organization administrator can confirm available models, included features, and usage limits for your account.",
  },
  terms: {
    title: "Terms of service · Draft",
    text: "Draft for owner and counsel review. Use only files, content, projects, and servers you are authorized to access. Review generated output and proposed actions before relying on or approving them. Availability, pricing, and support terms require owner approval before publication.",
  },
  privacy: {
    title: "Privacy notice · Draft",
    text: "Draft for owner and counsel review. Depending on the feature and model route you use, prompts, files, images, audio, and retrieved web content may be processed by configured providers. TosAI records account, usage, and audit information to operate the service. Retention periods, provider disclosures, and the privacy contact require confirmation before publication.",
  },
  status: {
    title: "Service status",
    text: "The API health check reports liveness. It does not check model provider availability or feature readiness.",
  },
  safety: {
    title: "Usage policy · Draft",
    text: "Use only resources you are authorized to access. Do not collect credentials, evade access controls or send unsolicited messages. Report suspected abuse through your organization or the in-app support form. Owner and counsel approval is pending.",
  },
  help: {
    title: "Help center",
    text: "Start a chat, select a model allowed by your plan, and review proposed actions before approving. The upload composer shows file limits. Ask your administrator about billing and plan eligibility. Use Report a problem in Settings when available.",
  },
  trust: {
    title: "Subprocessors and data processing · Draft",
    text: "Draft for owner and counsel review. Depending on deployment and the selected route, configured services may include OpenAI, Anthropic, Google Gemini, OpenRouter, and Brave. Public disclosure of current providers and retention terms requires owner approval.",
  },
  changelog: {
    title: "Release notes",
    text: "The current staging build includes scoped chat uploads, guarded coding, and optional audit and account controls. Ask your administrator which capabilities are available on your plan.",
  },
  signup: {
    title: "Request an account",
    text: "Self-service signup is closed. Ask your organization administrator for an account.",
  },
} as const;

export const dynamicParams = false;
export const metadata = { robots: { index: false, follow: false } };

export function generateStaticParams() {
  return Object.keys(pages).map((section) => ({ section }));
}

export default async function About({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params;
  if (!Object.hasOwn(pages, section)) notFound();
  const page = pages[section as keyof typeof pages];
  return <main className="page">
    <div className="page-inner">
      <nav className="row release-nav" aria-label="TosAI information">
        <Link href="/">Sign in</Link>
        <Link href="/about/product" aria-current={section === "product" ? "page" : undefined}>Product</Link>
        <Link href="/about/pricing" aria-current={section === "pricing" ? "page" : undefined}>Pricing</Link>
        <Link href="/about/safety" aria-current={section === "safety" ? "page" : undefined}>Usage policy</Link>
        <Link href="/about/help" aria-current={section === "help" ? "page" : undefined}>Help</Link>
        <Link href="/about/trust" aria-current={section === "trust" ? "page" : undefined}>Trust draft</Link>
        <Link href="/about/changelog" aria-current={section === "changelog" ? "page" : undefined}>Release notes</Link>
        <Link href="/about/status" aria-current={section === "status" ? "page" : undefined}>Status</Link>
        <Link href="/about/terms" aria-current={section === "terms" ? "page" : undefined}>Terms draft</Link>
        <Link href="/about/privacy" aria-current={section === "privacy" ? "page" : undefined}>Privacy draft</Link>
      </nav>
      <h1>{page.title}</h1>
      <p>{page.text}</p>
      {section === "status" && <a href="/api/health">Check API liveness</a>}
      {section === "product" && <Link href="/about/signup">Request an account</Link>}
    </div>
  </main>;
}
