/**
 * API configuration for server-side and client-side usage
 * 
 * Server-side (Next.js API routes): Use API_URL (Docker service name) or fallback to NEXT_PUBLIC_API_URL
 * Client-side: Use NEXT_PUBLIC_API_URL (public URL through proxy/router)
 */

// For server-side API routes - can use Docker service name.
// Routes append /api/v1/... themselves, so normalize the base URL: drop any
// trailing slashes and a trailing /api/v1 (so it works whether the env var is
// entered as "https://host", "https://host/", or "https://host/api/v1/").
const rawApiUrl =
  process.env.API_URL || process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"

export const SERVER_API_URL = rawApiUrl
  .replace(/\/+$/, "") // trailing slashes
  .replace(/\/api\/v1$/, "") // trailing /api/v1
  .replace(/\/+$/, "") // any slash left before it