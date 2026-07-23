// Typed access to the STT/TTS provider catalogs.
//
// stt.json / tts.json list a different set of providers per language (e.g. only
// Swahili has "msingi"), so TypeScript's literal inference produces a union of
// mismatched shapes and property accesses like `models.msingi` fail to compile.
// These wrappers give both catalogs a uniform, honest type: every provider key
// may or may not be present for a given language.

import sttJson from "@/stt.json"
import ttsJson from "@/tts.json"

export interface TtsProviderInfo {
  available?: boolean
  model?: string
  models?: string[]
  voices?: string[] | string
  recommended_voices?: string[]
  note?: string
}

export interface SttLanguageInfo {
  models: Partial<Record<string, string[]>>
}

export interface TtsLanguageInfo {
  models: Partial<Record<string, TtsProviderInfo>>
}

export const sttData = sttJson as unknown as {
  stt: { languages: Record<string, SttLanguageInfo> }
}

export const ttsData = ttsJson as unknown as {
  tts: { languages: Record<string, TtsLanguageInfo> }
}
