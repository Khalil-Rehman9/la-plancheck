import type { NextConfig } from "next";

/**
 * Where the Next.js server proxies `/api/*` to. The browser normally talks to the
 * API directly (NEXT_PUBLIC_API_URL); the rewrite lets it use same-origin `/api`
 * instead (e.g. behind one reverse proxy). API_INTERNAL_URL overrides the target
 * for server-side proxying when the API is reachable under a different host
 * (e.g. `http://api:8000` inside docker-compose).
 */
const apiTarget = (
  process.env.API_INTERNAL_URL ??
  process.env.NEXT_PUBLIC_API_URL ??
  "http://localhost:8000"
).replace(/\/+$/, "");

const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiTarget}/:path*` }];
  },
};

export default nextConfig;
