/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  env: {
    NEXT_PUBLIC_API_BASE_URL: process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000",
  },
  // TODO: Add image domains for external energy market logos/icons
  images: {
    domains: [],
  },
};

module.exports = nextConfig;
