import { describe, expect, it } from "vitest";
import { parseBuildEvent, readBuildEvents, type BuildEvent } from "./builds";

const stage = { seq: 0, at: "2026-03-01T10:00:00Z", stage: "dataset", status: "ok", summary: "s", counts: {}, detail: {} };

describe("build event stream", () => {
  it("ignores heartbeats and parses stage and done events", () => {
    expect(parseBuildEvent(": ping")).toBeNull();
    expect(parseBuildEvent(`event: stage\ndata: ${JSON.stringify(stage)}`)).toEqual({ type: "stage", stage });
    expect(parseBuildEvent('event: done\ndata: {"status":"failed","profile_id":null,"error":"x"}')).toEqual({
      type: "done",
      done: { status: "failed", profile_id: null, error: "x" },
    });
  });

  it("reads events split across chunks", async () => {
    const text = `: ping\n\nevent: stage\ndata: ${JSON.stringify(stage)}\n\nevent: done\ndata: {"status":"succeeded","profile_id":"p","error":null}\n\n`;
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        for (let i = 0; i < text.length; i += 7) controller.enqueue(encoder.encode(text.slice(i, i + 7)));
        controller.close();
      },
    });
    const events: BuildEvent[] = [];
    await readBuildEvents(new Response(body), (event) => events.push(event));
    expect(events.map((event) => event.type)).toEqual(["stage", "done"]);
  });
});
