"use client";

export default function AppError({ retry }: { retry: () => void }) {
  return <main className="page"><div className="page-inner">
    <h1 role="alert">TosAI couldn’t load this page</h1>
    <button className="btn" onClick={retry}>Try again</button>
  </div></main>;
}
