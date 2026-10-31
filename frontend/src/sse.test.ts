import { describe, expect, it } from "vitest";
import { parseSseBlock, readSse } from "./sse";

describe("parseSseBlock", () => {
  it("lee event y data, también con CRLF (sse-starlette)", () => {
    expect(parseSseBlock('event: final\r\ndata: {"a":1}')).toEqual({ event: "final", data: '{"a":1}' });
  });
  it("ignora comentarios/pings y bloques sin data", () => {
    expect(parseSseBlock(": ping - 2026")).toBeNull();
  });
  it("une varias líneas data", () => {
    expect(parseSseBlock("data: a\ndata: b")?.data).toBe("a\nb");
  });
});

describe("readSse", () => {
  it("reconstruye eventos partidos entre trozos de red", async () => {
    const chunks = ["event: token\r\ndata: {\"te", "xt\":\"ho\"}\r\n\r\nevent: final\r\n", "data: {}\r\n\r\n"];
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const c of chunks) controller.enqueue(new TextEncoder().encode(c));
        controller.close();
      },
    });
    const events = [];
    for await (const e of readSse(new Response(body))) events.push(e);
    expect(events).toEqual([
      { event: "token", data: '{"text":"ho"}' },
      { event: "final", data: "{}" },
    ]);
  });
});
