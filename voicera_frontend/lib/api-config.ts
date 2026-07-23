/**
 * API configuration for server-side and client-side usage
 * 
 * Server-side (Next.js API routes): Use API_URL (Docker service name) or fallback to NEXT_PUBLIC_API_URL
 * Client-side: Use NEXT_PUBLIC_API_URL (public URL through proxy/router)
 */

// For server-side API routes - can use Docker service name.
// Routes append /api/v1/... themselves, so strip the suffix if the env var
// includes it (NEXT_PUBLIC_API_URL is documented as http://host:8000/api/v1).
const rawApiUrl =
  process.env.API_URL || process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"

export const SERVER_API_URL = rawApiUrl.replace(/\/api\/v1\/?$/, "")