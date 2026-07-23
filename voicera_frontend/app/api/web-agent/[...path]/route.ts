import { NextRequest, NextResponse } from "next/server"
import { SERVER_API_URL } from "@/lib/api-config"

// Same-origin proxy to the backend web-agent voice channel. Keeps the public
// Mkulima demo working without CORS or exposing the backend URL to the client.
async function proxy(request: NextRequest, path: string[], method: "GET" | "POST") {
  const target = `${SERVER_API_URL}/api/v1/web-agent/${path.join("/")}`
  try {
    const init: RequestInit = {
      method,
      headers: { "Content-Type": "application/json" },
      // First turn cold-starts the GPUs; allow generous time.
      signal: AbortSignal.timeout(600_000),
    }
    if (method === "POST") init.body = await request.text()
    const response = await fetch(target, init)
    // Pass the body through as a stream so NDJSON events (LLM deltas,
    // per-sentence audio) reach the browser as they are produced.
    return new Response(response.body, {
      status: response.status,
      headers: {
        "Content-Type": response.headers.get("Content-Type") ?? "application/json",
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
      },
    })
  } catch (err) {
    return NextResponse.json(
      {
        error:
          err instanceof Error && err.name === "TimeoutError"
            ? "Huduma imechelewa / service timed out"
            : "Huduma haipatikani / service unreachable",
      },
      { status: 502 }
    )
  }
}

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> }
) {
  const { path } = await params
  return proxy(request, path, "GET")
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> }
) {
  const { path } = await params
  return proxy(request, path, "POST")
}
