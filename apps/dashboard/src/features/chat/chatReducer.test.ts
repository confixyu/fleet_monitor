import { addQuestion, applyChatEvent } from "./chatReducer";
import type { ChatEvent, ChatMessage } from "./chatTypes";

const run = (events: ChatEvent[]): ChatMessage[] =>
  events.reduce(applyChatEvent, addQuestion([], "¿Qué pasa?"));

describe("chat reducer", () => {
  it("adds the question and an empty assistant message", () => {
    const messages = addQuestion([], "hola");
    expect(messages.map((m) => [m.role, m.text])).toEqual([
      ["user", "hola"],
      ["assistant", ""],
    ]);
  });

  it("accumulates tokens into the assistant message", () => {
    const messages = run([
      { type: "token", text: "Hay " },
      { type: "token", text: "3 vehículos" },
      { type: "done" },
    ]);
    expect(messages[1]?.text).toBe("Hay 3 vehículos");
  });

  it("records each used tool once, by name", () => {
    const messages = run([
      { type: "tool_call", name: "list_vehicles" },
      { type: "tool_result", name: "list_vehicles", ok: true },
      { type: "tool_call", name: "list_vehicles" },
    ]);
    expect(messages[1]?.tools).toEqual(["list_vehicles"]);
  });

  it("maps error codes to Spanish degraded text", () => {
    const text = (code: string) => run([{ type: "error", code }])[1]?.error;
    expect(text("assistant_unavailable")).toMatch(/asistente no está disponible/i);
    expect(text("data_unavailable")).toMatch(/datos/i);
    expect(text("limit_exceeded")).toMatch(/límite de pasos o de tiempo/i);
    expect(text("limit_exceeded")).not.toMatch(/consultas/i);
    expect(text("stream_interrupted")).toBe("La respuesta se interrumpió. Intenta de nuevo.");
    expect(text("other")).toBeTruthy();
  });

  it("maps HTTP 429 to a rate-limit message", () => {
    const messages = run([{ type: "http_error", status: 429 }]);
    expect(messages[1]?.error).toMatch(/demasiadas/i);
  });

  it("does not mutate the previous state", () => {
    const before = addQuestion([], "x");
    applyChatEvent(before, { type: "token", text: "t" });
    expect(before[1]?.text).toBe("");
  });
});
