import type { ChatEvent, ChatMessage } from "./chatTypes";

const ERROR_TEXT: Record<string, string> = {
  assistant_unavailable: "El asistente no está disponible por ahora. El resto del panel sigue funcionando.",
  data_unavailable: "No se pudieron consultar los datos de la flota. Inténtalo de nuevo en unos instantes.",
  limit_exceeded: "La pregunta superó el límite de pasos o de tiempo del asistente. Reformúlala o inténtalo más tarde.",
  stream_interrupted: "La respuesta se interrumpió. Intenta de nuevo.",
};
const GENERIC_ERROR = "No se pudo obtener la respuesta del asistente.";
const RATE_LIMIT_ERROR = "Demasiadas preguntas seguidas. Espera un momento e inténtalo de nuevo.";
const SESSION_ERROR = "Tu sesión no permite usar el asistente.";

function errorText(event: Extract<ChatEvent, { type: "error" | "http_error" }>): string {
  if (event.type === "error") return ERROR_TEXT[event.code] ?? GENERIC_ERROR;
  if (event.status === 429) return RATE_LIMIT_ERROR;
  if (event.status === 401 || event.status === 403) return SESSION_ERROR;
  return GENERIC_ERROR;
}

/** Appends the operator question and an empty assistant message that the stream fills in. */
export function addQuestion(messages: ChatMessage[], text: string): ChatMessage[] {
  const id = messages.length;
  return [
    ...messages,
    { id, role: "user", text, tools: [] },
    { id: id + 1, role: "assistant", text: "", tools: [] },
  ];
}

function updateLast(messages: ChatMessage[], change: (m: ChatMessage) => ChatMessage): ChatMessage[] {
  const last = messages[messages.length - 1];
  if (!last || last.role !== "assistant") return messages;
  return [...messages.slice(0, -1), change(last)];
}

export function applyChatEvent(messages: ChatMessage[], event: ChatEvent): ChatMessage[] {
  switch (event.type) {
    case "token":
      return updateLast(messages, (m) => ({ ...m, text: m.text + event.text }));
    case "tool_call":
      return updateLast(messages, (m) =>
        m.tools.includes(event.name) ? m : { ...m, tools: [...m.tools, event.name] },
      );
    case "error":
    case "http_error":
      return updateLast(messages, (m) => ({ ...m, error: errorText(event) }));
    default:
      return messages;
  }
}
