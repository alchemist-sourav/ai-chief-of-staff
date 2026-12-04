/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  images: {
    remotePatterns: [
      {
        protocol: 'https',
        hostname: '**',
      },
    ],
  },
  experimental: {
    serverMinification: false,
  },
  async redirects() {
    return [
      { source: '/dashboard/chat', destination: '/chat', permanent: false },
      { source: '/dashboard/gmail', destination: '/gmail', permanent: false },
      { source: '/dashboard/tasks', destination: '/tasks', permanent: false },
      { source: '/dashboard/memory', destination: '/memory', permanent: false },
      { source: '/dashboard/approvals', destination: '/approvals', permanent: false },
      { source: '/dashboard/automations', destination: '/automations', permanent: false },
      { source: '/dashboard/settings', destination: '/settings', permanent: false },
    ]
  },
}

module.exports = nextConfig