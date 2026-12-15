/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  experimental: {
    // proxy.ts buffers request bodies (default 10MB); uploads are allowed up to 500MB.
    proxyClientMaxBodySize: '500mb',
  },
  output: 'standalone',
  images: {
    domains: ['localhost', '127.0.0.1'],
  },
  transpilePackages: ['zod'],
  webpack: (config) => {
    config.externals.push('pino-pretty', 'lokijs', 'encoding', 'node-gtts');
    // Fix for caniuse-lite module issue
    config.resolve.alias = {
      ...config.resolve.alias,
      'caniuse-lite/dist/unpacker/agents': false,
    };
    return config;
  },
  // Increase file upload size limits to match backend (500MB)
  serverRuntimeConfig: {
    bodyParser: {
      sizeLimit: '500mb',
    },
  },
  // Configure webpack to handle larger file uploads
  webpack: (config) => {
    config.experiments = { ...config.experiments, topLevelAwait: true };
    // Increase webpack file size limit
    config.optimization = {
      ...config.optimization,
      splitChunks: {
        ...config.optimization.splitChunks,
        maxSize: 500 * 1024 * 1024, // 500MB
      },
    };
    return config;
  },
};

module.exports = nextConfig;

