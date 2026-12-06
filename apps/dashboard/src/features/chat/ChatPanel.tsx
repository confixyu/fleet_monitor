import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { addQuestion, applyChatEvent } from "./chatReducer";
import { streamChat } from "./chatClient";
import { EXAMPLE_QUESTIONS } from "./chatSuggestions";
import type { ChatEvent, ChatMessage } from "./chatTypes";

const MAX_QUESTION_LENGTH = 1000;
const COUNTER_FROM = 900;

type Stream = (message: string, onEvent: (event: ChatEvent) => void, signal?: AbortSignal) => Promise<void>;

const isAbort = (error: unknown): boolean => error instanceof DOMException && error.name === "AbortError";

function SendIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <path d="M22 2 11 13M22 2l-7 20-4-9-9-4 20-7Z" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

// Message text is always a React text child, never HTML (A5).
function Message({ message, thinking }: { message: ChatMessage; thinking: boolean }) {
  return (
    <li className={`chat__message chat__message--${message.role}${message.error ? " chat__message--error" : ""}`}>
      {message.tools.length > 0 && (
        <div className="chat__tools">
          <span className="visually-hidden">Herramientas: </span>
          {message.tools.map((tool) => (
            <code key={tool} className="chat__tool">
              {tool}
            </code>
          ))}
        </div>
      )}
      {message.text && <p>{message.text}</p>}
      {thinking && (
        <p className="chat__thinking">Pensando…</p>
      )}
      {message.error && <p role="alert">{message.error}</p>}
    </li>
  );
}

export function ChatPanel({ stream = streamChat }: { stream?: Stream }) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const controller = useRef<AbortController | null>(null);
  const question = draft.trim();

  // Leaving the panel cancels the answer in flight.
  useEffect(() => () => controller.current?.abort(), []);

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [messages]);

  // The input is disabled while answering; give it back the focus once the answer is over.
  useEffect(() => {
    if (!pending && messages.length > 0) input.current?.focus();
  }, [pending, messages.length]);

  const send = async () => {
    if (pending || question.length === 0) return;
    setPending(true);
    setDraft("");
    setMessages((current) => addQuestion(current, question));
    const abort = new AbortController();
    controller.current = abort;
    const onEvent = (event: ChatEvent) => {
      if (!abort.signal.aborted) setMessages((current) => applyChatEvent(current, event));
    };
    try {
      await stream(question, onEvent, abort.signal);
    } catch (error) {
      if (!isAbort(error)) onEvent({ type: "http_error", status: 0 }); // network failure: degraded message
    } finally {
      if (!abort.signal.aborted) setPending(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void send();
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void send();
    }
  };

  const fillExample = (text: string) => {
    setDraft(text);
    input.current?.focus();
  };

  const last = messages[messages.length - 1];
  const thinkingId = pending && last && last.role === "assistant" && !last.text && !last.error ? last.id : null;

  return (
    <section className="chat" aria-label="Asistente">
      <div className="chat__scroll">
        {messages.length === 0 ? (
          <div className="chat__empty">
            <p>Prueba con una de estas preguntas:</p>
            {EXAMPLE_QUESTIONS.map((text) => (
              <button key={text} type="button" className="chat__example" onClick={() => fillExample(text)}>
                {text}
              </button>
            ))}
          </div>
        ) : (
          <ul className="chat__messages" aria-live="polite">
            {messages.map((m) => (
              <Message key={m.id} message={m} thinking={m.id === thinkingId} />
            ))}
          </ul>
        )}
        <div ref={end} />
      </div>
      <form className="chat__form" onSubmit={submit}>
        <label htmlFor="chat-question" className="visually-hidden">
          Pregunta
        </label>
        <div className="chat__row">
          <textarea
            id="chat-question"
            ref={input}
            rows={1}
            value={draft}
            maxLength={MAX_QUESTION_LENGTH}
            placeholder="Escribe tu pregunta…"
            disabled={pending}
            onKeyDown={onKeyDown}
            onChange={(e) => setDraft(e.target.value)}
          />
          <button type="submit" className="chat__send" aria-label="Enviar" disabled={pending || question.length === 0}>
            <SendIcon />
          </button>
        </div>
        {draft.length >= COUNTER_FROM && (
          <span className="chat__counter">
            {draft.length} / {MAX_QUESTION_LENGTH}
          </span>
        )}
      </form>
    </section>
  );
}
