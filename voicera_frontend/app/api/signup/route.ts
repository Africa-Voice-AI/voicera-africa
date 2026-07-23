import { NextRequest, NextResponse } from "next/server"
import { SERVER_API_URL } from "@/lib/api-config"

// Server-side proxy to the backend signup endpoint. Keeps auth calls
// same-origin (no CORS, no NEXT_PUBLIC URL juggling) and works in any
// environment via API_URL.
export async function POST(request: NextRequest) {
  try {
    const body = await request.json()
    const response = await fetch(`${SERVER_API_URL}/api/v1/users/signup`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
    const data = await response.json()
    if (!response.ok) {
      return NextResponse.json(
        { detail: data.detail || "Signup failed" },
        { status: response.status }
      )
    }
    return NextResponse.json(data)
  } catch (error) {
    console.error("Error during signup:", error)
    return NextResponse.json({ error: "Internal server error" }, { status: 500 })
  }
}
