export type ChatErrorCode = "assistant_unavailable" | "data_unavailable" | "limit_exceeded";

/** Events of the POST /v1/chat stream, plus a client-side HTTP failure. */
export type ChatEvent =
  | { type: "conversation"; conversationId: string }
  | { type: "tool_call"; name: string }
  | { type: "tool_result"; name: string; ok: boolean }
  | { type: "token"; text: string }
  | { type: "done" }
  | { type: "error"; code: string }
  | { type: "http_error"; status: number };

export interface ChatMessage {
  id: number;
  role: "user" | "assistant";
  text: string;
  tools: string[];
  /** Spanish degraded text; set when the answer failed. */
  error?: string;
}
