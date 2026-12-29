/**
 * Hands-free BT earbud wake-word + Web Speech API w/ automatic iOS/offline Whisper fallback (S8-T5).
 */

export type SttEngine = "web_speech" | "whisper_server_fallback";

export interface VoicePipelineConfig {
  wakeWord: string;
  webSpeechAvailable: boolean;
  isIosSafari: boolean;
  offlineMode: boolean;
}

export function chooseSttEngine(cfg: VoicePipelineConfig): SttEngine {
  if (cfg.isIosSafari || cfg.offlineMode || !cfg.webSpeechAvailable) {
    return "whisper_server_fallback";
  }
  return "web_speech";
}

export function extractWakeWordCommand(transcript: string, wakeWord: string): string | null {
  const lower = transcript.trim().toLowerCase();
  const wake = wakeWord.trim().toLowerCase();
  if (!wake || !lower.startsWith(wake)) return null;
  const rest = transcript.trim().slice(wake.length).replace(/^[,:\s]+/, "");
  return rest.length > 0 ? rest : null;
}

export interface AgentChatMessage {
  role: "operator" | "director" | "guardrail";
  text: string;
  severity: "info" | "clamped" | "rejected";
}
