import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Dataset } from "../api/types";
import { makeApi, makeHttp, renderWithProviders } from "../test/render";
import { LiveBuildPanel } from "./LiveBuildPanel";

const BUILD_ID = "b0000000-0000-4000-8000-0000000000a9";
const REFUSAL =
  "Daily decision-model limit reached: this build could need up to 8 calls, " +
  "but only 3 of 200 remain today (197 used). The allowance resets at 00:00 UTC.";

const dataset = {
  id: "0b8f6a52-6f0e-4c1e-9d8a-1d1c3f1e0a09",
  name: "Limit demo",
  status: "accepted",
} as Dataset;

function refusedStream(): Response {
  const stage = {
    seq: 0,
    at: "2026-03-01T10:00:02Z",
    stage: "narrative",
    status: "failed",
    summary: REFUSAL,
    counts: {},
    detail: {},
  };
  const done = { status: "failed", profile_id: null, error: REFUSAL };
  return new Response(
    `event: stage\ndata: ${JSON.stringify(stage)}\n\nevent: done\ndata: ${JSON.stringify(done)}\n\n`,
    { headers: { "Content-Type": "text/event-stream" } },
  );
}

describe("LiveBuildPanel", () => {
  it("shows why a build was refused for the daily decision-call limit", async () => {
    const fetchRaw = vi.fn(() => Promise.resolve(refusedStream()));
    const api = makeApi({ http: makeHttp({ fetchRaw }) });
    renderWithProviders(<LiveBuildPanel dataset={dataset} buildId={BUILD_ID} />, { api });

    const panel = await screen.findByTestId("live-build");
    expect(await within(panel).findByText(`Build failed: ${REFUSAL}`)).toBeInTheDocument();
    const stages = within(panel).getByRole("list", { name: "Live build stages" });
    expect(within(stages).getByText(REFUSAL)).toBeInTheDocument();
    expect(within(panel).queryByRole("link", { name: "Open the profile" })).not.toBeInTheDocument();
  });
});
