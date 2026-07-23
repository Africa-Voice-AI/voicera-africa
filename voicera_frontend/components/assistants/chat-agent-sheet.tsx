"use client"

import { useEffect, useRef, useState } from "react"
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
} from "@/components/ui/sheet"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Agent } from "@/lib/api"
import { Bot, Send, Mic, Square, Loader2, Volume2, User, Zap } from "lucide-react"

interface ChatAgentSheetProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  agent: Agent | null
  getAgentDisplayName: (agent: Agent) => string
}

interface Msg {
  role: "user" | "assistant"
  content: string
  timings?: { asr_s?: number; llm_s?: number; tts_s?: number; total_s?: number }
  echo?: boolean
}

interface AgentMeta {
  greeting_message?: string
  language?: string
  voice?: string
  llm_configured?: boolean
}

// Downsample a Float32 buffer to 16 kHz PCM16 for the Sauti ASR.
function toPcm16k(buffer: Float32Array, inputRate: number): ArrayBuffer {
  const ratio = inputRate / 16000
  const outLen = Math.floor(buffer.length / ratio)
  const out = new Int16Array(outLen)
  for (let i = 0; i < outLen; i++) {
    const s = buffer[Math.floor(i * ratio)] || 0
    out[i] = Math.max(-1, Math.min(1, s)) * 0x7fff
  }
  return out.buffer
}

export function ChatAgentSheet({
  open,
  onOpenChange,
  agent,
  getAgentDisplayName,
}: ChatAgentSheetProps) {
  const [messages, setMessages] = useState<Msg[]>([])
  const [input, setInput] = useState("")
  const [busy, setBusy] = useState(false)
  const [recording, setRecording] = useState(false)
  const [meta, setMeta] = useState<AgentMeta | null>(null)
  const [status, setStatus] = useState("")

  const scrollRef = useRef<HTMLDivElement>(null)
  const audioCtxRef = useRef<AudioContext | null>(null)
  const procRef = useRef<ScriptProcessorNode | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const chunksRef = useRef<Float32Array[]>([])
  const playerRef = useRef<HTMLAudioElement | null>(null)

  const agentId = agent?.agent_id

  // Load greeting when the sheet opens for an agent
  useEffect(() => {
    if (!open || !agentId) return
    setMessages([])
    setInput("")
    setStatus("")
    fetch(`/api/web-agent/${encodeURIComponent(agentId)}`)
      .then((r) => r.json())
      .then((m: AgentMeta) => {
        setMeta(m)
        if (m.greeting_message) {
          setMessages([{ role: "assistant", content: m.greeting_message }])
        }
      })
      .catch(() => setMeta(null))
  }, [open, agentId])

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" })
  }, [messages])

  useEffect(() => {
    if (!open) {
      stopRecording(true)
      playerRef.current?.pause()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const historyPayload = () =>
    messages
      .filter((m) => m.content)
      .map((m) => ({ role: m.role, content: m.content }))
      .slice(-12)

  async function sendText() {
    const text = input.trim()
    if (!text || busy || !agentId) return
    setInput("")
    setMessages((m) => [...m, { role: "user", content: text }])
    setBusy(true)
    setStatus("Inafikiria… / thinking")
    try {
      // speak:false so the text reply is never blocked by TTS (or a GPU cold
      // start); the voice is fetched in the background and plays when ready.
      const res = await fetch(`/api/web-agent/${encodeURIComponent(agentId)}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, history: historyPayload(), speak: false }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || d.error || `HTTP ${res.status}`)
      setMessages((m) => [
        ...m,
        { role: "assistant", content: d.reply, timings: d.timings, echo: !d.llm_used },
      ])
      setStatus("")
      if (d.reply) speakInBackground(d.reply)
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Error")
    } finally {
      setBusy(false)
    }
  }

  function playReply(b64: string) {
    const audio = new Audio(`data:audio/wav;base64,${b64}`)
    playerRef.current = audio
    audio.play().catch(() => {})
  }

  function speakInBackground(text: string) {
    if (!agentId) return
    fetch(`/api/web-agent/${encodeURIComponent(agentId)}/speak`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d?.audio_b64) playReply(d.audio_b64)
      })
      .catch(() => {})
  }

  async function startRecording() {
    if (busy || recording || !agentId) return
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      streamRef.current = stream
      const ctx = new AudioContext()
      audioCtxRef.current = ctx
      const source = ctx.createMediaStreamSource(stream)
      const proc = ctx.createScriptProcessor(4096, 1, 1)
      procRef.current = proc
      chunksRef.current = []
      proc.onaudioprocess = (e) => {
        chunksRef.current.push(new Float32Array(e.inputBuffer.getChannelData(0)))
      }
      source.connect(proc)
      proc.connect(ctx.destination)
      setRecording(true)
      setStatus("Inasikiliza… ongea / listening")
    } catch {
      setStatus("Ruhusu matumizi ya kipaza sauti / allow microphone access")
    }
  }

  async function stopRecording(discard = false) {
    if (!recording && !procRef.current) return
    const ctx = audioCtxRef.current
    const inputRate = ctx?.sampleRate || 48000
    procRef.current?.disconnect()
    streamRef.current?.getTracks().forEach((t) => t.stop())
    await ctx?.close().catch(() => {})
    procRef.current = null
    audioCtxRef.current = null
    streamRef.current = null
    setRecording(false)
    if (discard || !agentId) return

    const total = chunksRef.current.reduce((n, c) => n + c.length, 0)
    if (total < inputRate * 0.3) {
      setStatus("")
      return
    }
    const merged = new Float32Array(total)
    let off = 0
    for (const c of chunksRef.current) {
      merged.set(c, off)
      off += c.length
    }
    const pcm = toPcm16k(merged, inputRate)
    const bytes = new Uint8Array(pcm)
    let bin = ""
    for (let i = 0; i < bytes.length; i += 0x8000)
      bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
    const audio_b64 = btoa(bin)

    setBusy(true)
    setStatus("Inasindika sauti… / processing")
    try {
      const res = await fetch(`/api/web-agent/${encodeURIComponent(agentId)}/converse`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ audio_b64, history: historyPayload() }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || d.error || `HTTP ${res.status}`)
      if (d.transcript) setMessages((m) => [...m, { role: "user", content: d.transcript }])
      if (d.reply)
        setMessages((m) => [
          ...m,
          { role: "assistant", content: d.reply, timings: d.timings, echo: !d.llm_used },
        ])
      if (d.audio_b64) playReply(d.audio_b64)
      setStatus(d.transcript ? "" : d.error || "Sikukusikia / didn't catch that")
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Error")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full sm:max-w-xl p-0 flex flex-col">
        <SheetHeader className="space-y-3 p-6 border-b">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-emerald-100 flex items-center justify-center">
              <Bot className="h-5 w-5 text-emerald-600" />
            </div>
            <div>
              <SheetTitle className="text-left">
                {agent ? getAgentDisplayName(agent) : "Agent"}
              </SheetTitle>
              <SheetDescription className="text-left">
                Chat or talk with this agent · {meta?.language || "Swahili"}
                {meta && !meta.llm_configured && (
                  <span className="ml-2 text-amber-600">· echo mode (no LLM key)</span>
                )}
              </SheetDescription>
            </div>
          </div>
        </SheetHeader>

        {/* Conversation */}
        <div ref={scrollRef} className="flex-1 overflow-y-auto px-6 py-4 space-y-3">
          {messages.length === 0 && (
            <p className="text-sm text-slate-400 text-center mt-10">
              Anza mazungumzo — andika ujumbe au bonyeza kipaza sauti.
            </p>
          )}
          {messages.map((m, i) => (
            <div
              key={i}
              className={`flex gap-2 ${m.role === "user" ? "justify-end" : "justify-start"}`}
            >
              {m.role === "assistant" && (
                <div className="h-7 w-7 rounded-lg bg-emerald-100 flex items-center justify-center shrink-0 mt-0.5">
                  <Bot className="h-4 w-4 text-emerald-600" />
                </div>
              )}
              <div
                className={`max-w-[80%] rounded-2xl px-4 py-2 text-sm leading-relaxed ${
                  m.role === "user"
                    ? "bg-slate-900 text-white rounded-br-md"
                    : "bg-slate-100 text-slate-800 rounded-bl-md"
                }`}
              >
                <p className="whitespace-pre-wrap">{m.content}</p>
                {m.role === "assistant" && (m.timings || m.echo) && (
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    {m.echo && (
                      <span className="rounded-full bg-amber-100 text-amber-700 px-2 py-0.5 text-[10px]">
                        echo mode
                      </span>
                    )}
                    {m.timings?.asr_s != null && (
                      <Chip icon={Mic} label={`ASR ${m.timings.asr_s.toFixed(1)}s`} />
                    )}
                    {m.timings?.llm_s != null && (
                      <Chip icon={Bot} label={`LLM ${m.timings.llm_s.toFixed(1)}s`} />
                    )}
                    {m.timings?.tts_s != null && (
                      <Chip icon={Volume2} label={`TTS ${m.timings.tts_s.toFixed(1)}s`} />
                    )}
                    {m.timings?.total_s != null && (
                      <Chip icon={Zap} label={`${m.timings.total_s.toFixed(1)}s`} />
                    )}
                  </div>
                )}
              </div>
              {m.role === "user" && (
                <div className="h-7 w-7 rounded-lg bg-slate-200 flex items-center justify-center shrink-0 mt-0.5">
                  <User className="h-4 w-4 text-slate-600" />
                </div>
              )}
            </div>
          ))}
        </div>

        {/* Composer */}
        <div className="border-t p-4">
          {status && <p className="text-xs text-slate-500 mb-2 px-1">{status}</p>}
          <div className="flex items-center gap-2">
            <Button
              type="button"
              onClick={() => (recording ? stopRecording() : startRecording())}
              disabled={busy && !recording}
              variant="outline"
              size="icon"
              className={`h-11 w-11 rounded-xl shrink-0 ${
                recording ? "bg-red-50 border-red-300 text-red-600" : ""
              }`}
              title={recording ? "Stop and send" : "Hold-free voice: tap to talk, tap to send"}
            >
              {busy && !recording ? (
                <Loader2 className="h-5 w-5 animate-spin" />
              ) : recording ? (
                <Square className="h-4 w-4 fill-current" />
              ) : (
                <Mic className="h-5 w-5" />
              )}
            </Button>
            <Input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault()
                  sendText()
                }
              }}
              placeholder="Andika ujumbe… / type a message"
              disabled={busy || recording}
              className="h-11 rounded-xl"
            />
            <Button
              type="button"
              onClick={sendText}
              disabled={busy || recording || !input.trim()}
              size="icon"
              className="h-11 w-11 rounded-xl shrink-0 bg-slate-900 hover:bg-slate-800"
            >
              <Send className="h-5 w-5" />
            </Button>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  )
}

function Chip({
  icon: Icon,
  label,
}: {
  icon: React.ComponentType<{ className?: string }>
  label: string
}) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-white border border-slate-200 px-2 py-0.5 text-[10px] text-slate-500">
      <Icon className="h-2.5 w-2.5" />
      {label}
    </span>
  )
}
