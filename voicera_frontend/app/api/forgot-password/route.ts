import { NextRequest, NextResponse } from "next/server"
import { SERVER_API_URL } from "@/lib/api-config"

export async function POST(request: NextRequest) {
  try {
    const body = await request.json()
    const response = await fetch(`${SERVER_API_URL}/api/v1/users/forgot-password`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
    const data = await response.json()
    if (!response.ok) {
      return NextResponse.json(
        { detail: data.detail || "Request failed" },
        { status: response.status }
      )
    }
    return NextResponse.json(data)
  } catch (error) {
    console.error("Error during forgot-password:", error)
    return NextResponse.json({ error: "Internal server error" }, { status: 500 })
  }
}
