"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { motion, AnimatePresence } from "framer-motion"
import { Mic, Square, Loader2, Volume2, RotateCcw, Zap, Brain, Sprout, Gauge } from "lucide-react"

type Stage = "idle" | "recording" | "processing" | "speaking"

interface Timings {
  asr_s?: number
  llm_s?: number
  tts_s?: number
  total_s?: number
}

interface Turn {
  role: "user" | "assistant"
  content: string
  timings?: Timings
  echo?: boolean
}

const AGENT = "mkulima_msaidizi"

const SUGGESTIONS = [
  "Mahindi yangu yana wadudu. Nifanye nini?",
  "Ni wakati gani mzuri wa kupanda maharagwe?",
  "Udongo wangu ni mgumu, nitumie mbolea gani?",
  "Ninawezaje kuhifadhi mavuno ya mahindi?",
]

export default function MkulimaPage() {
  const [stage, setStage] = useState<Stage>("idle")
  const [turns, setTurns] = useState<Turn[]>([])
  const [status, setStatus] = useState("")
  const [greeting, setGreeting] = useState("")
  const [llmConfigured, setLlmConfigured] = useState<boolean | null>(null)
  const [elapsed, setElapsed] = useState(0)
  const [lastTotal, setLastTotal] = useState<number | null>(null)
  const [level, setLevel] = useState(0)

  const stageRef = useRef<Stage>("idle")
  const audioCtxRef = useRef<AudioContext | null>(null)
  const processorRef = useRef<ScriptProcessorNode | null>(null)
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const chunksRef = useRef<Float32Array[]>([])
  const inRateRef = useRef<number>(48000)
  const historyRef = useRef<{ role: string; content: string }[]>([])
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const playerRef = useRef<HTMLAudioElement | null>(null)
  stageRef.current = stage

  useEffect(() => {
    fetch(`/api/web-agent/${AGENT}`)
      .then((r) => r.json())
      .then((d) => {
        setGreeting(d.greeting_message || "")
        setLlmConfigured(Boolean(d.llm_configured))
      })
      .catch(() => setLlmConfigured(false))
    return () => {
      if (timerRef.current) clearInterval(timerRef.current)
      audioCtxRef.current?.close().catch(() => {})
      playerRef.current?.pause()
      streamRef.current?.getTracks().forEach((t) => t.stop())
    }
  }, [])

  // Downsample Float32 @ inRate -> Int16 PCM @ 16k
  const encodePcm16 = useCallback((chunks: Float32Array[], inRate: number): string => {
    let length = 0
    for (const c of chunks) length += c.length
    const merged = new Float32Array(length)
    let off = 0
    for (const c of chunks) {
      merged.set(c, off)
      off += c.length
    }
    const ratio = inRate / 16000
    const outLen = Math.floor(merged.length / ratio)
    const out = new Int16Array(outLen)
    for (let i = 0; i < outLen; i++) {
      const s = Math.max(-1, Math.min(1, merged[Math.floor(i * ratio)]))
      out[i] = s < 0 ? s * 0x8000 : s * 0x7fff
    }
    const bytes = new Uint8Array(out.buffer)
    let bin = ""
    for (let i = 0; i < bytes.length; i += 0x8000)
      bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
    return btoa(bin)
  }, [])

  const startRecording = useCallback(async () => {
    if (stageRef.current !== "idle") return
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      streamRef.current = stream
      const AudioCtx =
        window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
      const ctx = new AudioCtx()
      audioCtxRef.current = ctx
      inRateRef.current = ctx.sampleRate
      const source = ctx.createMediaStreamSource(stream)
      sourceRef.current = source
      const processor = ctx.createScriptProcessor(4096, 1, 1)
      processorRef.current = processor
      chunksRef.current = []
      processor.onaudioprocess = (e) => {
        const data = e.inputBuffer.getChannelData(0)
        chunksRef.current.push(new Float32Array(data))
        let peak = 0
        for (let i = 0; i < data.length; i += 64) peak = Math.max(peak, Math.abs(data[i]))
        setLevel(peak)
      }
      source.connect(processor)
      processor.connect(ctx.destination)
      setStage("recording")
      setStatus("Ninakusikiliza… ongea sasa")
      setElapsed(0)
      timerRef.current = setInterval(() => setElapsed((s) => s + 0.1), 100)
    } catch {
      setStatus("Ruhusu matumizi ya kipaza sauti / allow microphone")
    }
  }, [])

  const stopRecording = useCallback(() => {
    if (stageRef.current !== "recording") return
    if (timerRef.current) clearInterval(timerRef.current)
    setLevel(0)
    processorRef.current?.disconnect()
    sourceRef.current?.disconnect()
    streamRef.current?.getTracks().forEach((t) => t.stop())
    const audio_b64 = encodePcm16(chunksRef.current, inRateRef.current)
    audioCtxRef.current?.close().catch(() => {})
    audioCtxRef.current = null
    void send(audio_b64)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [encodePcm16])

  const send = async (audio_b64: string) => {
    setStage("processing")
    setStatus(
      turns.length === 0
        ? "Inasindika… (mara ya kwanza huchukua dakika 1-2 kuwasha GPU)"
        : "Inasindika…"
    )
    try {
      const res = await fetch(`/api/web-agent/${AGENT}/converse`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ audio_b64, history: historyRef.current }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.error || d.detail || `HTTP ${res.status}`)

      if (!d.transcript) {
        setStage("idle")
        setStatus(d.error || "Sikukusikia vizuri — jaribu tena")
        return
      }
      setTurns((t) => [
        ...t,
        { role: "user", content: d.transcript },
        { role: "assistant", content: d.reply, timings: d.timings, echo: !d.llm_used },
      ])
      historyRef.current = [
        ...historyRef.current,
        { role: "user", content: d.transcript },
        { role: "assistant", content: d.reply },
      ].slice(-12)
      if (d.timings?.total_s) setLastTotal(d.timings.total_s)

      if (d.audio_b64) {
        const player = new Audio(`data:audio/wav;base64,${d.audio_b64}`)
        playerRef.current = player
        setStage("speaking")
        setStatus("Inajibu…")
        player.onended = () => {
          setStage("idle")
          setStatus("")
        }
        await player.play().catch(() => {
          setStage("idle")
          setStatus("")
        })
      } else {
        setStage("idle")
        setStatus(d.error || "")
      }
    } catch (err) {
      setStage("idle")
      setStatus(err instanceof Error ? err.message : "Hitilafu / error")
    }
  }

  const reset = () => {
    playerRef.current?.pause()
    setTurns([])
    historyRef.current = []
    setStage("idle")
    setStatus("")
  }

  const busy = stage === "processing" || stage === "speaking"
  const orb =
    stage === "recording"
      ? "from-emerald-500 to-green-700 shadow-emerald-500/40"
      : stage === "processing"
        ? "from-amber-500 to-orange-600 shadow-amber-500/40"
        : stage === "speaking"
          ? "from-lime-500 to-emerald-600 shadow-lime-500/40"
          : "from-emerald-700 to-green-900 shadow-emerald-800/40"

  return (
    <div className="min-h-screen bg-gradient-to-b from-emerald-950 via-green-950 to-slate-950 text-emerald-50">
      <header className="flex items-center justify-between px-6 py-4 border-b border-white/10">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-gradient-to-br from-lime-400 to-emerald-600 flex items-center justify-center">
            <Sprout className="h-5 w-5 text-white" />
          </div>
          <div>
            <h1 className="font-semibold leading-tight">
              Mkulima Msaidizi <span className="text-lime-400 font-normal">· VoicERA</span>
            </h1>
            <p className="text-xs text-emerald-200/70">
              Msaidizi wa kilimo kwa sauti · Kiswahili · Sauti AI kwenye Modal GPUs
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {lastTotal != null && (
            <span className="hidden sm:inline-flex items-center gap-1.5 rounded-full border border-lime-400/30 bg-lime-400/10 px-3 py-1 text-xs text-lime-200">
              <Gauge className="h-3.5 w-3.5" /> {lastTotal.toFixed(1)}s / jibu
            </span>
          )}
          {llmConfigured === false && (
            <span className="inline-flex items-center rounded-full border border-amber-400/30 bg-amber-400/10 px-3 py-1 text-xs text-amber-200">
              Echo mode — no LLM key
            </span>
          )}
          {turns.length > 0 && (
            <button
              onClick={reset}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-3 py-1 text-xs text-emerald-100 hover:bg-white/10"
            >
              <RotateCcw className="h-3 w-3" /> Anza upya
            </button>
          )}
        </div>
      </header>

      <main className="mx-auto grid max-w-6xl gap-8 px-6 py-8 lg:grid-cols-[1fr_400px]">
        <section className="flex flex-col items-center justify-center min-h-[58vh]">
          <motion.button
            onMouseDown={startRecording}
            onMouseUp={stopRecording}
            onTouchStart={(e) => {
              e.preventDefault()
              void startRecording()
            }}
            onTouchEnd={(e) => {
              e.preventDefault()
              stopRecording()
            }}
            disabled={busy}
            animate={{ scale: stage === "recording" ? 1 + level * 0.3 : 1 }}
            transition={{ type: "spring", stiffness: 300, damping: 18 }}
            className={`relative h-44 w-44 rounded-full bg-gradient-to-br ${orb} shadow-2xl flex items-center justify-center select-none touch-none disabled:cursor-wait`}
            aria-label="Shikilia useme"
          >
            {stage === "processing" ? (
              <Loader2 className="h-14 w-14 text-white animate-spin" />
            ) : stage === "speaking" ? (
              <Volume2 className="h-14 w-14 text-white" />
            ) : stage === "recording" ? (
              <Square className="h-12 w-12 text-white" fill="currentColor" />
            ) : (
              <Mic className="h-14 w-14 text-white" />
            )}
          </motion.button>

          <div className="mt-6 text-center min-h-14">
            <p className="text-lg font-medium">
              {stage === "idle" && "Shikilia kitufe useme"}
              {stage === "recording" && `Inarekodi… ${elapsed.toFixed(1)}s`}
              {stage === "processing" && "Inafikiria…"}
              {stage === "speaking" && "Inajibu…"}
            </p>
            <p className="text-sm text-emerald-200/70 mt-1">
              {stage === "idle" ? "Bonyeza na ushikilie, useme Kiswahili, kisha achilia" : status}
            </p>
          </div>

          {turns.length === 0 && stage === "idle" && (
            <div className="mt-5 flex flex-wrap items-center justify-center gap-2 max-w-lg">
              <span className="w-full text-center text-xs text-emerald-300/60 mb-1">Jaribu kuuliza:</span>
              {SUGGESTIONS.map((s) => (
                <span
                  key={s}
                  className="rounded-full border border-white/10 bg-white/5 px-3 py-1 text-xs text-emerald-100/90"
                >
                  “{s}”
                </span>
              ))}
            </div>
          )}
        </section>

        <section className="flex flex-col rounded-2xl border border-white/10 bg-black/20 backdrop-blur min-h-[58vh] max-h-[74vh]">
          <div className="border-b border-white/10 px-4 py-3 text-sm font-medium flex items-center gap-2">
            <Sprout className="h-4 w-4 text-lime-400" /> Mazungumzo
          </div>
          <div className="flex-1 overflow-y-auto px-4 py-4 space-y-3">
            {turns.length === 0 && greeting && (
              <div className="rounded-2xl rounded-bl-md bg-white/5 border border-white/10 px-4 py-2.5 text-sm max-w-[88%]">
                {greeting}
              </div>
            )}
            {turns.length === 0 && !greeting && (
              <p className="text-sm text-emerald-300/50 text-center mt-10">
                Mazungumzo yako yataonekana hapa, pamoja na kasi ya kila hatua.
              </p>
            )}
            <AnimatePresence initial={false}>
              {turns.map((turn, i) => (
                <motion.div
                  key={i}
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  className={`flex ${turn.role === "user" ? "justify-end" : "justify-start"}`}
                >
                  <div
                    className={`max-w-[88%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
                      turn.role === "user"
                        ? "bg-lime-500/15 border border-lime-400/25 rounded-br-md"
                        : "bg-white/5 border border-white/10 rounded-bl-md"
                    }`}
                  >
                    <p>{turn.content}</p>
                    {turn.role === "assistant" && (turn.timings || turn.echo) && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {turn.echo && (
                          <span className="rounded-full bg-amber-400/15 border border-amber-400/25 px-2 py-0.5 text-[10px] text-amber-200">
                            echo
                          </span>
                        )}
                        {turn.timings?.asr_s != null && (
                          <Chip icon={Mic} label="ASR" v={turn.timings.asr_s} />
                        )}
                        {turn.timings?.llm_s != null && (
                          <Chip icon={Brain} label="LLM" v={turn.timings.llm_s} />
                        )}
                        {turn.timings?.tts_s != null && (
                          <Chip icon={Volume2} label="TTS" v={turn.timings.tts_s} />
                        )}
                        {turn.timings?.total_s != null && (
                          <Chip icon={Zap} label="jumla" v={turn.timings.total_s} highlight />
                        )}
                      </div>
                    )}
                  </div>
                </motion.div>
              ))}
            </AnimatePresence>
          </div>
          <footer className="border-t border-white/10 px-4 py-2.5 text-[11px] text-emerald-300/50">
            Sauti ASR + Sauti TTS V2 (Msingi AI) · GPU kwenye Modal · muda halisi wa kila hatua
          </footer>
        </section>
      </main>
    </div>
  )
}

function Chip({
  icon: Icon,
  label,
  v,
  highlight,
}: {
  icon: React.ComponentType<{ className?: string }>
  label: string
  v: number
  highlight?: boolean
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] border ${
        highlight
          ? "bg-lime-400/15 border-lime-400/30 text-lime-200"
          : "bg-white/5 border-white/10 text-emerald-200/80"
      }`}
    >
      <Icon className="h-2.5 w-2.5" />
      {label} {v.toFixed(1)}s
    </span>
  )
}
