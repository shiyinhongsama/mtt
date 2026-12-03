import { beforeEach, describe, expect, it, vi } from "vitest";
import { newClientMessageId, parseSseFrame, streamRunEvents } from "./api";
import { setToken } from "../api";

function sseResponse(chunks: string[]): Response {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      const encoder = new TextEncoder();
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

beforeEach(() => {
  setToken("test-token");
});

describe("parseSseFrame", () => {
  it("parses event, data and id lines and ignores comments", () => {
    expect(parseSseFrame(": ping")).toBeNull();
    expect(parseSseFrame("id: 7\nevent: run.status\ndata: {\"status\":\"running\"}")).toEqual({
      event: "run.status", data: '{"status":"running"}', id: 7,
    });
  });
});

describe("streamRunEvents", () => {
  it("emits events in order and stops on close, carrying auth and after", async () => {
    const fetchMock = vi.fn().mockResolvedValue(sseResponse([
      ": connected\n\n",
      'id: 3\nevent: run.status\ndata: {"status":"running"}\n\n',
      'id: 4\nevent: message.completed\ndata: {"text":"你好"}\n\n',
      'event: close\ndata: {"status":"succeeded"}\n\n',
    ]));
    vi.stubGlobal("fetch", fetchMock);
    const events: string[] = [];
    let closed = "";
    await streamRunEvents(42, {
      onEvent: (e) => events.push(`${e.id}:${e.type}:${e.data.status ?? e.data.text}`),
      onClose: (status) => { closed = status; },
      onError: (e) => { throw e; },
    }, { after: 2 });
    expect(events).toEqual(["3:run.status:running", "4:message.completed:你好"]);
    expect(closed).toBe("succeeded");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/agent/runs/42/events?after=2");
    expect(init.headers.Authorization).toBe("Bearer test-token");
  });

  it("reassembles frames split across chunks", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(sseResponse([
      'id: 1\nevent: run.st', 'atus\ndata: {"status":"run', 'ning"}\n\nevent: close\ndata: {"status":"failed"}\n\n',
    ])));
    const events: string[] = [];
    let closed = "";
    await streamRunEvents(1, {
      onEvent: (e) => events.push(e.type),
      onClose: (s) => { closed = s; },
      onError: (e) => { throw e; },
    });
    expect(events).toEqual(["run.status"]);
    expect(closed).toBe("failed");
  });

  it("reports http failures via onError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("nope", { status: 500 })));
    const errors: string[] = [];
    await streamRunEvents(1, { onEvent: () => {}, onClose: () => {}, onError: (e) => errors.push(e.message) });
    expect(errors).toEqual(["事件流打开失败 (500)"]);
  });

  it("stays silent when aborted", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new DOMException("aborted", "AbortError")));
    const controller = new AbortController();
    controller.abort();
    const errors: string[] = [];
    await streamRunEvents(1, { onEvent: () => {}, onClose: () => {}, onError: (e) => errors.push(e.message) },
      { signal: controller.signal });
    expect(errors).toEqual([]);
  });
});

describe("newClientMessageId", () => {
  it("generates unique ids", () => {
    expect(newClientMessageId()).not.toBe(newClientMessageId());
  });
});
