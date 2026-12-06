export interface SseMessage {
  event: string;
  data: string;
}

export interface SseParser {
  /** Feeds a decoded chunk and returns the events completed by it. */
  push(chunk: string): SseMessage[];
}

const DEFAULT_EVENT = "message";

function parseBlock(block: string): SseMessage | null {
  let event = DEFAULT_EVENT;
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice("event:".length).trim();
    else if (line.startsWith("data:")) data.push(line.slice("data:".length).trimStart());
  }
  return data.length > 0 ? { event, data: data.join("\n") } : null;
}

export function createSseParser(): SseParser {
  let buffer = "";
  return {
    push(chunk) {
      buffer = (buffer + chunk).replace(/\r\n/g, "\n");
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() ?? "";
      return blocks.flatMap((block) => {
        const message = parseBlock(block);
        return message ? [message] : [];
      });
    },
  };
}
