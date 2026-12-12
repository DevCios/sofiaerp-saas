/** En producción NGINX envía /api al backend; la reescritura sirve para desarrollo. */
const api = process.env.API_INTERNAL_URL || 'http://localhost:8000'

export default {
  output: 'standalone',
  poweredByHeader: false,
  async rewrites() {
    return [{ source: '/api/:path*', destination: `${api}/api/:path*` }]
  },
}
