import type { NextConfig } from "next";

// The API and the media files both live on the Python service. Proxying them
// through Next keeps the browser on one origin, so there are no CORS preflights
// and no absolute URLs baked into components.
// Cloud hosts expose another service as either a public hostname or a private
// `host:port`. API_ORIGIN remains the explicit override for other platforms.
const API_ORIGIN =
  process.env.API_ORIGIN ??
  (process.env.API_EXTERNAL_HOSTNAME
    ? `https://${process.env.API_EXTERNAL_HOSTNAME}`
    : undefined) ??
  (process.env.API_HOSTPORT
    ? `http://${process.env.API_HOSTPORT}`
    : "http://127.0.0.1:8000");

const nextConfig: NextConfig = {
  // The dev server binds localhost, but the app is routinely opened at
  // 127.0.0.1:3000. Without this, Next treats that origin as foreign and blocks
  // its dev resources -- the HMR handshake fails and the client never hydrates,
  // so every panel shows its server-rendered initial state.
  allowedDevOrigins: ["127.0.0.1"],
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${API_ORIGIN}/api/:path*` },
      { source: "/media/:path*", destination: `${API_ORIGIN}/media/:path*` },
    ];
  },
};

export default nextConfig;
