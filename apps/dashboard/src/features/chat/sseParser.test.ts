import { createSseParser } from "./sseParser";

describe("createSseParser", () => {
  it("parses complete events", () => {
    const parser = createSseParser();
    expect(parser.push('event: token\ndata: {"text":"a"}\n\nevent: done\ndata: {}\n\n')).toEqual([
      { event: "token", data: '{"text":"a"}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("supports an event split between two chunks", () => {
    const parser = createSseParser();
    expect(parser.push('event: tok')).toEqual([]);
    expect(parser.push('en\ndata: {"text":"hola"}\n')).toEqual([]);
    expect(parser.push("\n")).toEqual([{ event: "token", data: '{"text":"hola"}' }]);
  });

  it("handles CRLF line endings", () => {
    const parser = createSseParser();
    expect(parser.push("event: done\r\ndata: {}\r\n\r\n")).toEqual([{ event: "done", data: "{}" }]);
  });
});
