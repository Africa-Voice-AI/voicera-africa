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
import {
  Bot,
  Send,
  Mic,
  Loader2,
  Volume2,
  User,
  Zap,
  PhoneOff,
  AudioLines,
} from "lucide-react"

interface ChatAgentSheetProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  agent: Agent | null
  getAgentDisplayName: (agent: Agent) => string
}

interface Msg {
  role: "user" | "assistant"
  content: string
  timings?: { asr_s?: number; llm_s?: number; ttfa_s?: number; total_s?: number }
  echo?: boolean
  streaming?: boolean
}

interface AgentMeta {
  greeting_message?: string
  language?: string
  voice?: string
  llm_configured?: boolean
}

type VoiceState = "off" | "connecting" | "listening" | "capturing" | "processing" | "speaking"

// The realtime pipeline runs internally at 16kHz mono PCM16 and does not
// accept arbitrary declared input rates, so the mic capture is resampled to
// 16kHz client-side before every chunk is sent — regardless of the browser's
// native AudioContext rate (typically 44.1/48kHz).
const REALTIME_SAMPLE_RATE = 16000
const REALTIME_CONNECT_TIMEOUT_MS = 12000
// Last-resort watchdog for the /stream NDJSON reader: the backend's own
// OpenAI call now times out at 30s and always yields a "done" event, so
// under normal failure this never fires. It exists for the case where even
// that doesn't happen — a wedged proxy or a connection dropped without a
// FIN — which otherwise left the UI stuck in "Inafikiria..." indefinitely.
const STREAM_INACTIVITY_TIMEOUT_MS = 45000
const VAD_START_RMS = 0.02
const VAD_END_RMS = 0.012
const VAD_START_MS = 180
const VAD_END_MS = 850
const MIN_VOICED_MS = 350
const PRE_ROLL_CHUNKS = 8

function resampleTo16k(input: Float32Array, srcRate: number): Float32Array {
  if (srcRate === REALTIME_SAMPLE_RATE) return input
  const ratio = srcRate / REALTIME_SAMPLE_RATE
  const outLength = Math.max(1, Math.floor(input.length / ratio))
  const output = new Float32Array(outLength)
  for (let i = 0; i < outLength; i++) {
    const srcIndex = i * ratio
    const i0 = Math.floor(srcIndex)
    const i1 = Math.min(i0 + 1, input.length - 1)
    const frac = srcIndex - i0
    output[i] = input[i0] * (1 - frac) + input[i1] * frac
  }
  return output
}

function pcm16Base64(samples: Float32Array): string {
  const buffer = new ArrayBuffer(samples.length * 2)
  const view = new DataView(buffer)
  for (let i = 0, off = 0; i < samples.length; i++, off += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true)
  }
  const bytes = new Uint8Array(buffer)
  let bin = ""
  for (let i = 0; i < bytes.length; i += 0x8000)
    bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(bin)
}

interface RealtimeSessionBootstrap {
  wss_url: string
  instructions: string
  voice: string
  greeting: string
  tools: Array<Record<string, unknown>>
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
  const [meta, setMeta] = useState<AgentMeta | null>(null)
  const [status, setStatus] = useState("")
  const [voiceState, setVoiceState] = useState<VoiceState>("off")

  const scrollRef = useRef<HTMLDivElement>(null)
  const audioCtxRef = useRef<AudioContext | null>(null)
  const procRef = useRef<ScriptProcessorNode | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const playerRef = useRef<HTMLAudioElement | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const pcmSourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set())
  const pcmEndTimeRef = useRef(0)

  // Sequential playback queue for pipelined sentence audio (typed-chat path)
  const audioQueueRef = useRef<string[]>([])
  const playingRef = useRef(false)
  const streamDoneRef = useRef(true)

  // Realtime voice transport — turn-taking (speech_started/stopped, barge-in)
  // is decided server-side by the pipeline's own VAD; the client just streams
  // mic audio continuously and reacts to the events it gets back.
  const modeRef = useRef<VoiceState>("off")
  const wsRef = useRef<WebSocket | null>(null)
  const realtimeTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const ringRef = useRef<Float32Array[]>([])
  const utteranceRef = useRef<Float32Array[]>([])
  const speechMsRef = useRef(0)
  const silenceMsRef = useRef(0)
  const voicedMsRef = useRef(0)
  const assistantStartedRef = useRef(false)
  const messagesRef = useRef<Msg[]>([])
  messagesRef.current = messages

  const agentId = agent?.agent_id

  function setMode(m: VoiceState) {
    modeRef.current = m
    setVoiceState(m)
  }

  // Open: load agent meta + greeting; pre-warm the speech GPUs and KEEP them
  // warm while the chat stays open (they scale down after idle, which shows
  // up as a sudden 10s+ ASR spike mid-conversation).
  useEffect(() => {
    if (!open || !agentId) return
    setMessages([])
    setInput("")
    setStatus("")
    const warm = () => fetch(`/api/web-agent/warmup`, { method: "POST" }).catch(() => {})
    warm()
    // Must stay under the engine's scaledown_window (90s, see
    // S2S_SCALEDOWN_WINDOW_S in modal_app_voicera.py) or the container goes
    // cold again between pings, defeating the point of this timer.
    const warmTimer = setInterval(warm, 60_000)
    fetch(`/api/web-agent/${encodeURIComponent(agentId)}`)
      .then((r) => r.json())
      .then((m: AgentMeta) => {
        setMeta(m)
        if (m.greeting_message) {
          setMessages([{ role: "assistant", content: m.greeting_message }])
        }
      })
      .catch(() => setMeta(null))
    return () => clearInterval(warmTimer)
  }, [open, agentId])

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" })
  }, [messages, voiceState])

  useEffect(() => {
    if (!open) endConversation()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const historyPayload = () =>
    messagesRef.current
      .filter((m) => m.content)
      .map((m) => ({ role: m.role, content: m.content }))
      .slice(-12)

  // ---------- audio playback queue ----------
  function enqueueAudio(b64: string) {
    audioQueueRef.current.push(b64)
    pumpAudio()
  }

  function enqueuePcmAudio(b64: string, sampleRate: number) {
    const binary = atob(b64)
    const sampleCount = Math.floor(binary.length / 2)
    if (!sampleCount) return
    const samples = new Float32Array(sampleCount)
    for (let index = 0; index < sampleCount; index++) {
      const low = binary.charCodeAt(index * 2)
      const high = binary.charCodeAt(index * 2 + 1)
      const value = (high << 8) | low
      const signed = value >= 0x8000 ? value - 0x10000 : value
      samples[index] = signed / 0x8000
    }

    let ctx = audioCtxRef.current
    if (!ctx || ctx.state === "closed") {
      ctx = new AudioContext()
      audioCtxRef.current = ctx
    }
    if (ctx.state === "suspended") void ctx.resume()

    const buffer = ctx.createBuffer(1, samples.length, sampleRate)
    buffer.getChannelData(0).set(samples)
    const source = ctx.createBufferSource()
    source.buffer = buffer
    source.connect(ctx.destination)

    const startAt = Math.max(ctx.currentTime + 0.03, pcmEndTimeRef.current)
    pcmEndTimeRef.current = startAt + buffer.duration
    pcmSourcesRef.current.add(source)
    playingRef.current = true
    if (modeRef.current !== "off") {
      setMode("speaking")
      setStatus("Inajibuâ€¦ (unaweza kumkatiza)")
    }
    source.onended = () => {
      pcmSourcesRef.current.delete(source)
      if (pcmSourcesRef.current.size === 0 && !playerRef.current) {
        playingRef.current = false
        pcmEndTimeRef.current = 0
        maybeFinishSpeaking()
      }
    }
    source.start(startAt)
  }

  function pumpAudio() {
    if (playingRef.current) return
    const next = audioQueueRef.current.shift()
    if (!next) {
      maybeFinishSpeaking()
      return
    }
    playingRef.current = true
    if (modeRef.current !== "off") {
      setMode("speaking")
      setStatus("Inajibu… (unaweza kumkatiza)")
    }
    const audio = new Audio(`data:audio/wav;base64,${next}`)
    playerRef.current = audio
    audio.onended = () => {
      playerRef.current = null
      playingRef.current = false
      pumpAudio()
    }
    audio.play().catch(() => {
      playerRef.current = null
      playingRef.current = false
      pumpAudio()
    })
  }

  function maybeFinishSpeaking() {
    if (
      streamDoneRef.current &&
      !playingRef.current &&
      pcmSourcesRef.current.size === 0 &&
      audioQueueRef.current.length === 0 &&
      (modeRef.current === "speaking" || modeRef.current === "processing")
    ) {
      setMode("listening")
      setStatus("Nakusikiliza…")
    }
  }

  function stopPlayback() {
    audioQueueRef.current = []
    playerRef.current?.pause()
    playerRef.current = null
    for (const source of pcmSourcesRef.current) {
      try {
        source.stop()
      } catch {
        // The source may already have ended.
      }
    }
    pcmSourcesRef.current.clear()
    pcmEndTimeRef.current = 0
    playingRef.current = false
  }

  // ---------- streaming turn (shared by text + voice) ----------
  async function runStream(payload: Record<string, unknown>) {
    if (!agentId) return
    abortRef.current?.abort()
    const ac = new AbortController()
    abortRef.current = ac
    streamDoneRef.current = false
    let assistantStarted = false
    let asrS: number | undefined
    let timedOut = false
    let watchdog: ReturnType<typeof setTimeout> | null = null
    const armWatchdog = () => {
      if (watchdog) clearTimeout(watchdog)
      watchdog = setTimeout(() => {
        timedOut = true
        ac.abort()
      }, STREAM_INACTIVITY_TIMEOUT_MS)
    }

    try {
      armWatchdog()
      const res = await fetch(`/api/web-agent/${encodeURIComponent(agentId)}/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...payload, history: historyPayload() }),
        signal: ac.signal,
      })
      if (!res.ok || !res.body) {
        const d = await res.json().catch(() => ({}))
        throw new Error(d.detail || d.error || `HTTP ${res.status}`)
      }

      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buf = ""

      const handle = (evt: Record<string, unknown>) => {
        if (evt.type === "transcript") {
          asrS = evt.asr_s as number | undefined
          setMessages((m) => [...m, { role: "user", content: String(evt.text) }])
          setStatus("Inafikiria…")
        } else if (evt.type === "delta") {
          if (!assistantStarted) {
            assistantStarted = true
            setMessages((m) => [
              ...m,
              { role: "assistant", content: String(evt.text), streaming: true },
            ])
          } else {
            setMessages((m) => {
              const copy = [...m]
              const last = copy[copy.length - 1]
              if (last?.role === "assistant" && last.streaming) {
                copy[copy.length - 1] = { ...last, content: last.content + String(evt.text) }
              }
              return copy
            })
          }
        } else if (evt.type === "sentence_audio") {
          if (evt.audio_b64) enqueueAudio(String(evt.audio_b64))
        } else if (evt.type === "audio_chunk") {
          if (evt.audio_b64) enqueuePcmAudio(String(evt.audio_b64), Number(evt.sample_rate) || 16000)
        } else if (evt.type === "done") {
          const timings = { ...(evt.timings as Msg["timings"]), asr_s: asrS }
          setMessages((m) => {
            const copy = [...m]
            const last = copy[copy.length - 1]
            if (last?.role === "assistant" && last.streaming) {
              copy[copy.length - 1] = {
                ...last,
                content: String(evt.reply || last.content),
                timings,
                echo: !evt.llm_used,
                streaming: false,
              }
            }
            return copy
          })
          setStatus("")
        } else if (evt.type === "error") {
          setStatus(String(evt.error))
        }
      }

      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        armWatchdog()
        buf += decoder.decode(value, { stream: true })
        let nl
        while ((nl = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, nl).trim()
          buf = buf.slice(nl + 1)
          if (!line) continue
          try {
            handle(JSON.parse(line))
          } catch {
            /* partial line noise */
          }
        }
      }
    } catch (err) {
      // A dropped/stalled connection can leave the last assistant bubble
      // mid-sentence with its cursor stuck on forever — close it out
      // whenever the stream ends abnormally, not just on a clean "done".
      setMessages((m) => {
        const copy = [...m]
        const last = copy[copy.length - 1]
        if (last?.role === "assistant" && last.streaming) {
          copy[copy.length - 1] = { ...last, streaming: false }
        }
        return copy
      })
      if (timedOut) {
        setStatus("Muda umeisha, jaribu tena / timed out, try again")
      } else if (!(err instanceof DOMException && err.name === "AbortError")) {
        setStatus(err instanceof Error ? err.message : "Error")
      }
    } finally {
      if (watchdog) clearTimeout(watchdog)
      streamDoneRef.current = true
      if (modeRef.current === "processing") maybeFinishSpeaking()
    }
  }

  // ---------- text chat ----------
  async function sendText() {
    const text = input.trim()
    if (!text || busy || !agentId) return
    setInput("")
    setMessages((m) => [...m, { role: "user", content: text }])
    setBusy(true)
    setStatus("Inafikiria…")
    try {
      await runStream({ message: text, speak: true })
    } finally {
      setBusy(false)
    }
  }

  // ---------- realtime voice transport ----------
  function startAssistantBubble() {
    assistantStartedRef.current = true
    setMessages((m) => [...m, { role: "assistant", content: "", streaming: true }])
  }

  function appendAssistantClause(text: string) {
    if (!assistantStartedRef.current) startAssistantBubble()
    setMessages((m) => {
      const copy = [...m]
      const last = copy[copy.length - 1]
      if (last?.role === "assistant" && last.streaming) {
        copy[copy.length - 1] = {
          ...last,
          content: last.content ? `${last.content} ${text}` : text,
        }
      }
      return copy
    })
  }

  function finalizeAssistantBubble() {
    if (!assistantStartedRef.current) return
    assistantStartedRef.current = false
    setMessages((m) => {
      const copy = [...m]
      const last = copy[copy.length - 1]
      if (last?.role === "assistant" && last.streaming) {
        copy[copy.length - 1] = { ...last, streaming: false }
      }
      return copy
    })
  }

  async function handleFunctionCall(evt: Record<string, unknown>) {
    if (!agentId) return
    const name = String(evt.name || "")
    const callId = String(evt.call_id || "")
    let args: Record<string, unknown> = {}
    try {
      args = JSON.parse(String(evt.arguments || "{}"))
    } catch {
      /* malformed arguments — send empty object through */
    }
    let output: unknown
    try {
      const res = await fetch(`/api/web-agent/${encodeURIComponent(agentId)}/execute-tool`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, arguments: args }),
      })
      output = await res.json()
    } catch (err) {
      output = { ok: false, error: err instanceof Error ? err.message : "tool execution failed" }
    }
    const ws = wsRef.current
    if (!ws || ws.readyState !== WebSocket.OPEN) return
    ws.send(
      JSON.stringify({
        type: "conversation.item.create",
        item: { type: "function_call_output", call_id: callId, output: JSON.stringify(output) },
      })
    )
    ws.send(JSON.stringify({ type: "response.create" }))
  }

  function handleRealtimeEvent(evt: Record<string, unknown>) {
    switch (evt.type) {
      case "input_audio_buffer.speech_started":
        if (modeRef.current === "speaking") stopPlayback() // barge-in
        setMode("capturing")
        setStatus("Ongea…")
        break
      case "input_audio_buffer.speech_stopped":
        setMode("processing")
        setStatus("Inafikiria…")
        break
      case "conversation.item.input_audio_transcription.completed":
        if (evt.transcript) {
          setMessages((m) => [...m, { role: "user", content: String(evt.transcript) }])
        }
        break
      case "response.created":
        streamDoneRef.current = false
        break
      case "response.output_audio.delta":
        if (evt.delta) enqueuePcmAudio(String(evt.delta), REALTIME_SAMPLE_RATE)
        break
      case "response.output_audio_transcript.done":
        if (evt.transcript) appendAssistantClause(String(evt.transcript))
        break
      case "response.function_call_arguments.done":
        void handleFunctionCall(evt)
        break
      case "response.done":
        streamDoneRef.current = true
        finalizeAssistantBubble()
        maybeFinishSpeaking()
        break
      case "error": {
        const message = (evt.error as { message?: string } | undefined)?.message
        setStatus(message || "Error")
        break
      }
      default:
        break
    }
  }

  async function sendUtterance(chunks: Float32Array[], sampleRate: number) {
    const sampleCount = chunks.reduce((total, chunk) => total + chunk.length, 0)
    const samples = new Float32Array(sampleCount)
    let offset = 0
    for (const chunk of chunks) {
      samples.set(chunk, offset)
      offset += chunk.length
    }
    setStatus("Inasikia…")
    await runStream({
      audio_b64: pcm16Base64(resampleTo16k(samples, sampleRate)),
      mime_type: "audio/pcm",
      speak: true,
    })
  }

  function startTurnBasedVoice() {
    const processor = procRef.current
    const context = audioCtxRef.current
    if (!processor || !context || modeRef.current === "off") return

    if (realtimeTimeoutRef.current) {
      clearTimeout(realtimeTimeoutRef.current)
      realtimeTimeoutRef.current = null
    }

    const socket = wsRef.current
    wsRef.current = null
    if (socket) {
      socket.onclose = null
      socket.onerror = null
      socket.close()
    }

    ringRef.current = []
    utteranceRef.current = []
    speechMsRef.current = 0
    silenceMsRef.current = 0
    voicedMsRef.current = 0
    const chunkMs = (4096 / context.sampleRate) * 1000

    processor.onaudioprocess = (event) => {
      const mode = modeRef.current
      if (mode === "off" || mode === "connecting" || mode === "processing") return

      const samples = new Float32Array(event.inputBuffer.getChannelData(0))
      let energy = 0
      for (const sample of samples) energy += sample * sample
      const rms = Math.sqrt(energy / samples.length)

      ringRef.current.push(samples)
      if (ringRef.current.length > PRE_ROLL_CHUNKS) ringRef.current.shift()

      if (mode === "listening" || mode === "speaking") {
        speechMsRef.current = rms > VAD_START_RMS ? speechMsRef.current + chunkMs : 0
        if (speechMsRef.current < VAD_START_MS) return
        if (mode === "speaking") {
          stopPlayback()
          abortRef.current?.abort()
        }
        utteranceRef.current = [...ringRef.current]
        voicedMsRef.current = speechMsRef.current
        silenceMsRef.current = 0
        speechMsRef.current = 0
        setMode("capturing")
        setStatus("Ongea…")
        return
      }

      if (mode !== "capturing") return
      utteranceRef.current.push(samples)
      if (rms > VAD_END_RMS) {
        silenceMsRef.current = 0
        voicedMsRef.current += chunkMs
      } else {
        silenceMsRef.current += chunkMs
      }
      if (silenceMsRef.current < VAD_END_MS) return

      const voicedDuration = voicedMsRef.current
      const utterance = utteranceRef.current
      utteranceRef.current = []
      if (voicedDuration >= MIN_VOICED_MS) {
        setMode("processing")
        void sendUtterance(utterance, context.sampleRate)
      } else {
        setMode("listening")
        setStatus("Nakusikiliza…")
      }
    }

    setMode("listening")
    setStatus("Nakusikiliza… ongea tu, kama simu")
  }

  // ---------- hands-free conversation ----------
  async function startConversation() {
    // Guard set synchronously (before any await) so a second click while
    // still connecting — e.g. during a slow Modal cold start — is a no-op
    // instead of opening a second WebSocket against a single-session pool.
    if (modeRef.current !== "off" || !agentId) return
    setMode("connecting")
    setStatus("Inaunganisha…")
    try {
      // Bootstrap fetch and mic permission don't depend on each other — run
      // them concurrently so mic-permission wait time doesn't stack on top of
      // the bootstrap round trip before we can even attempt the WS connect.
      const [bootstrap, stream] = await Promise.all([
        (async (): Promise<RealtimeSessionBootstrap | null> => {
          try {
            const bootstrapRes = await fetch(
              `/api/web-agent/${encodeURIComponent(agentId)}/realtime-session`,
              { signal: AbortSignal.timeout(8000) }
            )
            if (bootstrapRes.ok) return await bootstrapRes.json()
          } catch {
            // Falls through to turn-based voice below.
          }
          return null
        })(),
        navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        }),
      ])
      streamRef.current = stream
      const ctx = new AudioContext()
      audioCtxRef.current = ctx
      const source = ctx.createMediaStreamSource(stream)
      const proc = ctx.createScriptProcessor(4096, 1, 1)
      procRef.current = proc
      source.connect(proc)
      proc.connect(ctx.destination)

      if (!bootstrap?.wss_url) {
        startTurnBasedVoice()
        return
      }

      const ws = new WebSocket(bootstrap.wss_url)
      wsRef.current = ws
      assistantStartedRef.current = false
      realtimeTimeoutRef.current = setTimeout(() => {
        if (wsRef.current === ws && ws.readyState !== WebSocket.OPEN) {
          startTurnBasedVoice()
        }
      }, REALTIME_CONNECT_TIMEOUT_MS)

      ws.onopen = () => {
        if (wsRef.current !== ws) return
        if (realtimeTimeoutRef.current) {
          clearTimeout(realtimeTimeoutRef.current)
          realtimeTimeoutRef.current = null
        }
        ws.send(
          JSON.stringify({
            type: "session.update",
            session: {
              type: "realtime",
              instructions: bootstrap.instructions,
              tools: bootstrap.tools,
              audio: { output: { voice: bootstrap.voice } },
            },
          })
        )
        setMode("listening")
        setStatus("Nakusikiliza… ongea tu, kama simu")
      }
      ws.onmessage = (event) => {
        try {
          handleRealtimeEvent(JSON.parse(event.data))
        } catch {
          /* ignore malformed frames */
        }
      }
      ws.onerror = () => {
        if (wsRef.current === ws) startTurnBasedVoice()
      }
      ws.onclose = () => {
        if (wsRef.current === ws && modeRef.current !== "off") startTurnBasedVoice()
      }

      proc.onaudioprocess = (e) => {
        if (modeRef.current === "off" || ws.readyState !== WebSocket.OPEN) return
        const data = new Float32Array(e.inputBuffer.getChannelData(0))
        const resampled = resampleTo16k(data, ctx.sampleRate)
        ws.send(
          JSON.stringify({ type: "input_audio_buffer.append", audio: pcm16Base64(resampled) })
        )
      }

    } catch {
      endConversation()
      setStatus("Ruhusu matumizi ya kipaza sauti / allow microphone access")
    }
  }

  function endConversation() {
    setMode("off")
    if (realtimeTimeoutRef.current) {
      clearTimeout(realtimeTimeoutRef.current)
      realtimeTimeoutRef.current = null
    }
    abortRef.current?.abort()
    stopPlayback()
    procRef.current?.disconnect()
    procRef.current = null
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    audioCtxRef.current?.close().catch(() => {})
    audioCtxRef.current = null
    const ws = wsRef.current
    wsRef.current = null
    ws?.close()
    assistantStartedRef.current = false
    setStatus("")
  }

  const orbClass =
    voiceState === "capturing"
      ? "bg-red-500 shadow-red-300 scale-110"
      : voiceState === "processing" || voiceState === "connecting"
        ? "bg-amber-500 shadow-amber-300"
        : voiceState === "speaking"
          ? "bg-blue-500 shadow-blue-300"
          : "bg-emerald-500 shadow-emerald-300"

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex h-dvh w-full min-w-0 flex-col gap-0 p-0 sm:max-w-xl">
        <SheetHeader className="shrink-0 space-y-3 border-b p-4 pr-12 pt-[max(1rem,env(safe-area-inset-top))] sm:p-6 sm:pr-12">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-emerald-100 flex items-center justify-center">
              <Bot className="h-5 w-5 text-emerald-600" />
            </div>
            <div className="min-w-0">
              <SheetTitle className="truncate text-left">
                {agent ? getAgentDisplayName(agent) : "Agent"}
              </SheetTitle>
              <SheetDescription className="text-left text-xs sm:text-sm">
                Mazungumzo ya sauti au maandishi · {meta?.language || "Swahili"}
                {meta && !meta.llm_configured && (
                  <span className="ml-2 text-amber-600">· echo mode (no LLM key)</span>
                )}
              </SheetDescription>
            </div>
          </div>
        </SheetHeader>

        {/* Conversation */}
        <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4 sm:px-6 space-y-3">
          {messages.length === 0 && (
            <p className="text-sm text-slate-400 text-center mt-10">
              Anza mazungumzo — bonyeza kitufe cha sauti au andika ujumbe.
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
                className={`max-w-[85%] rounded-2xl px-4 py-2 text-[15px] leading-relaxed ${
                  m.role === "user"
                    ? "bg-slate-900 text-white rounded-br-md"
                    : "bg-slate-100 text-slate-800 rounded-bl-md"
                }`}
              >
                <p className="whitespace-pre-wrap">
                  {m.content}
                  {m.streaming && (
                    <span className="inline-block w-1.5 h-4 ml-0.5 bg-slate-400 animate-pulse align-middle" />
                  )}
                </p>
                {m.role === "assistant" && !m.streaming && (m.timings || m.echo) && (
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
                    {m.timings?.ttfa_s != null && (
                      <Chip icon={Volume2} label={`sauti ${m.timings.ttfa_s.toFixed(1)}s`} />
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
        <div className="border-t p-3 sm:p-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] shrink-0">
          {status && (
            <p className="text-xs text-slate-500 mb-2 px-1 text-center sm:text-left">{status}</p>
          )}

          {voiceState !== "off" ? (
            /* Live conversation mode: hands-free, like a phone call */
            <div className="flex items-center justify-center gap-3 py-1 sm:gap-6">
              <div className="relative flex items-center justify-center">
                {(voiceState === "listening" || voiceState === "capturing") && (
                  <span
                    className={`absolute inline-flex h-16 w-16 rounded-full opacity-30 animate-ping ${
                      voiceState === "capturing" ? "bg-red-400" : "bg-emerald-400"
                    }`}
                  />
                )}
                <div
                  className={`relative h-16 w-16 rounded-full flex items-center justify-center text-white shadow-lg transition-all duration-200 ${orbClass}`}
                >
                  {voiceState === "processing" || voiceState === "connecting" ? (
                    <Loader2 className="h-7 w-7 animate-spin" />
                  ) : voiceState === "speaking" ? (
                    <Volume2 className="h-7 w-7" />
                  ) : (
                    <AudioLines className="h-7 w-7" />
                  )}
                </div>
              </div>
              <div className="min-w-20 text-xs text-slate-600 sm:min-w-24 sm:text-sm">
                {voiceState === "connecting" && "Inaunganisha…"}
                {voiceState === "listening" && "Nakusikiliza…"}
                {voiceState === "capturing" && "Ongea…"}
                {voiceState === "processing" && "Inafikiria…"}
                {voiceState === "speaking" && "Inajibu…"}
              </div>
              <Button
                type="button"
                onClick={endConversation}
                variant="outline"
                className="h-12 px-4 rounded-xl border-red-200 text-red-600 hover:bg-red-50"
                title="Maliza mazungumzo"
                aria-label="Maliza mazungumzo"
              >
                <PhoneOff className="h-5 w-5" />
              </Button>
            </div>
          ) : (
            /* Idle: start voice or type */
            <div className="flex items-center gap-2">
              <Button
                type="button"
                onClick={startConversation}
                className="h-12 px-4 rounded-xl shrink-0 bg-emerald-600 hover:bg-emerald-700 text-white"
                title="Anza mazungumzo ya sauti - hands-free"
                aria-label="Anza mazungumzo ya sauti"
              >
                <Mic className="h-5 w-5 sm:mr-2" />
                <span className="hidden sm:inline">Ongea</span>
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
                placeholder="Andika ujumbe…"
                disabled={busy}
                className="h-12 rounded-xl text-base"
              />
              <Button
                type="button"
                onClick={sendText}
                disabled={busy || !input.trim()}
                size="icon"
                className="h-12 w-12 rounded-xl shrink-0 bg-slate-900 hover:bg-slate-800"
                aria-label="Tuma ujumbe"
              >
                {busy ? <Loader2 className="h-5 w-5 animate-spin" /> : <Send className="h-5 w-5" />}
              </Button>
            </div>
          )}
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
