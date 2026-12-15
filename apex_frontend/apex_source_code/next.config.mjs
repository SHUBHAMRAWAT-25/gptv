/** @type {import('next').NextConfig} */
const nextConfig = {
  // Don't advertise Next.js version in response headers
  poweredByHeader: false,

  // Enable gzip/brotli compression
  compress: true,

  images: {
    // Restrict to specific known hostnames — never use wildcard *
    remotePatterns: [
      {
        protocol: "https",
        hostname: "**.nse.co.in",
      },
      {
        protocol: "https",
        hostname: "**.nseindia.com",
      },
      {
        protocol: "https",
        hostname: "**.google.com",
      },
      {
        protocol: "https",
        hostname: "**.googletagmanager.com",
      },
      {
        protocol: "https",
        hostname: "**.youtube.com",
      },
    ],
  },
};

export default nextConfig;
