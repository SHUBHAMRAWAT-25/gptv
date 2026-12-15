import type { NextConfig } from "next";
import path from "node:path";
import { fileURLToPath } from "node:url";

const projectRoot = path.dirname(fileURLToPath(import.meta.url));

const nextConfig: NextConfig = {
  reactStrictMode: true,
  outputFileTracingRoot: projectRoot,
  experimental: {
    // Proxy buffers request bodies. Default is 10MB; uploads are allowed up to 500MB.
    proxyClientMaxBodySize: "500mb",
  },
  poweredByHeader: false,
  compress: true,
  output: "standalone",
  // Next.js 15+ renamed experimental.serverComponentsExternalPackages.
  serverExternalPackages: ["samlify", "node-gtts"],
  images: {
    remotePatterns: [
      { protocol: "http", hostname: "localhost" },
      { protocol: "http", hostname: "127.0.0.1" },
      { protocol: "https", hostname: "**.nse.co.in" },
      { protocol: "https", hostname: "**.nseindia.com" },
      { protocol: "https", hostname: "**.google.com" },
      { protocol: "https", hostname: "**.googletagmanager.com" },
      { protocol: "https", hostname: "**.youtube.com" },
    ],
  },
  transpilePackages: ["zod"],
  webpack: (config) => {
    config.externals.push("pino-pretty", "lokijs", "encoding", "node-gtts");
    config.resolve.alias = {
      ...config.resolve.alias,
      "caniuse-lite/dist/unpacker/agents": false,
    };
    config.experiments = { ...config.experiments, topLevelAwait: true };
    config.optimization = {
      ...config.optimization,
      splitChunks: {
        ...config.optimization.splitChunks,
        maxSize: 500 * 1024 * 1024,
      },
    };
    return config;
  },
};

export default nextConfig;
