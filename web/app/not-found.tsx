import Link from "next/link";

export default function NotFound() {
  return <main className="page"><div className="page-inner">
    <h1>Page not found</h1>
    <Link href="/">Return to TosAI</Link>
  </div></main>;
}
