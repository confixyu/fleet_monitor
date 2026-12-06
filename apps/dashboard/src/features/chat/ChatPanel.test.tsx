import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { ChatPanel } from "./ChatPanel";
import type { ChatEvent } from "./chatTypes";

const sse = (...events: [string, unknown][]): string =>
  events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join("");

function stubFetch(body: string, status = 200) {
  const encoder = new TextEncoder();
  const mock = vi.fn(async () => {
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        // Split mid-event to exercise chunk reassembly through the real client.
        const middle = Math.floor(body.length / 2);
        controller.enqueue(encoder.encode(body.slice(0, middle)));
        controller.enqueue(encoder.encode(body.slice(middle)));
        controller.close();
      },
    });
    return new Response(status === 200 ? stream : null, { status });
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

function ask(text: string) {
  fireEvent.change(screen.getByLabelText("Pregunta"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
}

describe("ChatPanel", () => {
  it("A5: renders HTML in the answer as literal text", async () => {
    const payload = "<img src=x onerror=alert(1)>";
    stubFetch(sse(["token", { text: payload }], ["done", { usage: {} }]));
    const { container } = render(<ChatPanel />);
    ask("hola");
    expect(await screen.findByText(payload)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });

  it("shows the tool used by the agent", async () => {
    stubFetch(
      sse(
        ["tool_call", { name: "list_vehicles", args: {} }],
        ["tool_result", { name: "list_vehicles", ok: true }],
        ["token", { text: "ok" }],
        ["done", { usage: {} }],
      ),
    );
    render(<ChatPanel />);
    ask("estado");
    expect(await screen.findByText(/list_vehicles/)).toBeInTheDocument();
  });

  it("shows the degraded message on assistant_unavailable", async () => {
    stubFetch(sse(["error", { code: "assistant_unavailable", message: "x" }]));
    render(<ChatPanel />);
    ask("estado");
    expect(await screen.findByText(/asistente no está disponible/i)).toBeInTheDocument();
  });

  it("shows a message on HTTP 429", async () => {
    stubFetch("", 429);
    render(<ChatPanel />);
    ask("estado");
    expect(await screen.findByText(/demasiadas/i)).toBeInTheDocument();
  });

  it("posts to the relative route with credentials include", async () => {
    const mock = stubFetch(sse(["done", { usage: {} }]));
    render(<ChatPanel />);
    ask("hola");
    await waitFor(() => expect(mock).toHaveBeenCalled());
    const [url, init] = mock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/v1/chat");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    expect(JSON.parse(init.body as string)).toEqual({ message: "hola" });
  });

  it("disables the button while answering and limits the input to 1000 characters", async () => {
    stubFetch(sse(["done", { usage: {} }]));
    render(<ChatPanel />);
    expect(screen.getByLabelText("Pregunta")).toHaveAttribute("maxlength", "1000");
    expect(screen.getByRole("button", { name: "Enviar" })).toBeDisabled();
    ask("hola");
    expect(screen.getByRole("button", { name: "Enviar" })).toBeDisabled();
    await waitFor(() => expect(screen.getByLabelText("Pregunta")).toHaveValue(""));
  });

  it("Enter sends the question and Shift+Enter does not", async () => {
    const mock = stubFetch(sse(["done", { usage: {} }]));
    render(<ChatPanel />);
    const input = screen.getByLabelText("Pregunta");
    fireEvent.change(input, { target: { value: "hola" } });
    fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
    expect(mock).not.toHaveBeenCalled();
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(mock).toHaveBeenCalledTimes(1));
  });

  it("example questions only fill and focus the input, without calling fetch", () => {
    const mock = stubFetch(sse(["done", { usage: {} }]));
    render(<ChatPanel />);
    fireEvent.click(screen.getByRole("button", { name: "¿Dónde está el SIM-0016?" }));
    const input = screen.getByLabelText("Pregunta");
    expect(input).toHaveValue("¿Dónde está el SIM-0016?");
    expect(input).toHaveFocus();
    expect(mock).not.toHaveBeenCalled();
  });

  it("hides the examples once there are messages", async () => {
    stubFetch(sse(["done", { usage: {} }]));
    render(<ChatPanel />);
    expect(screen.getByRole("button", { name: "¿Qué alertas críticas hay abiertas?" })).toBeInTheDocument();
    ask("hola");
    await waitFor(() => expect(screen.queryByRole("button", { name: "¿Qué alertas críticas hay abiertas?" })).toBeNull());
  });

  it("shows Thinking while the assistant has no text yet", async () => {
    let release: () => void = () => undefined;
    const stream = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          release = resolve;
        }),
    );
    render(<ChatPanel stream={stream} />);
    ask("hola");
    expect(await screen.findByText("Pensando…")).toBeInTheDocument();
    release();
    await waitFor(() => expect(screen.queryByText("Pensando…")).toBeNull());
  });

  it("shows the character counter only from 900 characters", () => {
    render(<ChatPanel />);
    const input = screen.getByLabelText("Pregunta");
    fireEvent.change(input, { target: { value: "a".repeat(899) } });
    expect(screen.queryByText(/\/ 1000/)).toBeNull();
    fireEvent.change(input, { target: { value: "a".repeat(900) } });
    expect(screen.getByText("900 / 1000")).toBeInTheDocument();
  });

  it("OA1: unmounting with an answer in flight aborts the request and stops updates", async () => {
    let signal: AbortSignal | undefined;
    let emit: (event: ChatEvent) => void = () => undefined;
    const stream = vi.fn((_q: string, onEvent: (event: ChatEvent) => void, s?: AbortSignal) => {
      signal = s;
      emit = onEvent;
      return new Promise<void>(() => undefined);
    });
    const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { unmount } = render(<ChatPanel stream={stream} />);
    ask("hola");
    await waitFor(() => expect(stream).toHaveBeenCalled());
    expect(signal?.aborted).toBe(false);
    unmount();
    expect(signal?.aborted).toBe(true);
    emit({ type: "token", text: "late" });
    expect(errors).not.toHaveBeenCalled();
    errors.mockRestore();
  });

  it("OA1: an AbortError is a silent cancellation, not an error message", async () => {
    const stream = vi.fn(async () => {
      throw new DOMException("aborted", "AbortError");
    });
    render(<ChatPanel stream={stream} />);
    ask("hola");
    await waitFor(() => expect(stream).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByLabelText("Pregunta")).not.toBeDisabled());
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("OA3: a body truncated after a token shows the interrupted message", async () => {
    stubFetch(sse(["token", { text: "parcial" }]));
    render(<ChatPanel />);
    ask("hola");
    expect(await screen.findByText("La respuesta se interrumpió. Intenta de nuevo.")).toBeInTheDocument();
  });

  it("a complete stream does not show the interrupted message", async () => {
    stubFetch(sse(["token", { text: "ok" }], ["done", { usage: {} }]));
    render(<ChatPanel />);
    ask("hola");
    expect(await screen.findByText("ok")).toBeInTheDocument();
    expect(screen.queryByText(/interrumpió/)).toBeNull();
  });
});
