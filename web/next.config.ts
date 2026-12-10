import type { NextConfig } from "next";

const api = process.env.TOSAI_API_URL ?? "http://127.0.0.1:8090";

const nextConfig: NextConfig = {
  async headers() {
    return [{ source: "/share", headers: [
      { key: "X-Robots-Tag", value: "noindex, nofollow" },
      { key: "Referrer-Policy", value: "no-referrer" },
      { key: "Content-Security-Policy", value: "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self'; img-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'" },
    ] }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${api}/:path*` }];
  },
};

// The production kit serves the exported UI and proxies the API in nginx.
const staticExport: NextConfig = { output: "export" };
export default process.env.TOSAI_WEB_STATIC_EXPORT === "1" ? staticExport : nextConfig;
