import { apiFetch } from "../../api/client";
import type { ChatEvent } from "./chatTypes";
import { createSseParser, type SseMessage } from "./sseParser";

function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {};
}

function toChatEvent({ event, data }: SseMessage): ChatEvent | null {
  let payload: Record<string, unknown>;
  try {
    payload = asRecord(JSON.parse(data));
  } catch {
    return null; // malformed frame: ignore it rather than break the stream
  }
  switch (event) {
    case "conversation":
      return { type: "conversation", conversationId: String(payload.conversation_id ?? "") };
    case "tool_call":
      return { type: "tool_call", name: String(payload.name ?? "") };
    case "tool_result":
      return { type: "tool_result", name: String(payload.name ?? ""), ok: payload.ok === true };
    case "token":
      return { type: "token", text: String(payload.text ?? "") };
    case "done":
      return { type: "done" };
    case "error":
      return { type: "error", code: String(payload.code ?? "") };
    default:
      return null;
  }
}

/** POSTs the question and reports each SSE event; HTTP failures arrive as `http_error`. */
export async function streamChat(
  message: string,
  onEvent: (event: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await apiFetch("/v1/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ message }),
    signal,
  });
  if (!response.ok || !response.body) {
    onEvent({ type: "http_error", status: response.status });
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = createSseParser();
  let finished = false;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      for (const sse of parser.push(decoder.decode(value, { stream: true }))) {
        const event = toChatEvent(sse);
        if (event?.type === "done" || event?.type === "error") finished = true;
        if (event) onEvent(event);
      }
    }
  } finally {
    // Release the connection whether the stream ended, failed or was aborted.
    await reader.cancel().catch(() => undefined);
  }
  // The body ended without a terminal event: the answer is incomplete.
  if (!finished) onEvent({ type: "error", code: "stream_interrupted" });
}
