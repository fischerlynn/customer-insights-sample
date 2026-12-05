import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Build } from "../api/builds";
import { makeApi, makeHttp, renderWithProviders } from "../test/render";
import { BuildTimeline } from "./BuildTimeline";

const BUILD_ID = "b0000000-0000-4000-8000-000000000001";

const stored: Build = {
  id: BUILD_ID,
  dataset_id: "0b8f6a52-6f0e-4c1e-9d8a-1d1c3f1e0a01",
  profile_id: "p0000000-0000-4000-8000-000000000001",
  status: "succeeded",
  started_at: "2026-03-01T10:00:00Z",
  finished_at: "2026-03-01T10:00:03Z",
  started_by: "orchard-admin",
  error: null,
  decision_calls: 2,
  stages: [
    {
      seq: 0,
      at: "2026-03-01T10:00:00Z",
      stage: "dataset",
      status: "ok",
      summary: "Read 1200 rows for 300 customers.",
      counts: { rows: 1200, customers: 300, gate_findings: 0 },
      detail: {},
    },
    {
      seq: 1,
      at: "2026-03-01T10:00:01Z",
      stage: "traits",
      status: "ok",
      summary: "Tested 8 traits.",
      counts: { tested: 8, kept: 7, suppressed_small_groups: 1, min_group_size: 10 },
      detail: {},
    },
    {
      seq: 2,
      at: "2026-03-01T10:00:02Z",
      stage: "narrative",
      status: "ok",
      summary: "Text from writer was rejected; the fixed template is shown.",
      counts: { sentences: 2, sentences_passed: 1, decision_calls: 2 },
      detail: {
        sentences: [
          {
            text: "Valuable customers show a lift of 3.4.",
            evidence_ids: ["e1"],
            checks: [
              { name: "shape", passed: true, detail: null },
              { name: "citations_exist", passed: true, detail: null },
              { name: "numbers_match", passed: true, detail: null },
              { name: "claims_supported", passed: true, detail: "score 0.91" },
            ],
            decision_score: 0.91,
          },
          {
            text: "They love the sea.",
            evidence_ids: ["e1"],
            checks: [
              { name: "shape", passed: true, detail: null },
              { name: "citations_exist", passed: true, detail: null },
              { name: "numbers_match", passed: true, detail: null },
              { name: "claims_supported", passed: false, detail: "score 0.20" },
            ],
            decision_score: 0.2,
          },
        ],
      },
    },
    {
      seq: 3,
      at: "2026-03-01T10:00:03Z",
      stage: "stored",
      status: "failed",
      summary: "Could not store.",
      counts: {},
      detail: {},
    },
  ],
};

function renderTimeline() {
  const getJson = vi.fn(() => Promise.resolve(stored));
  const api = makeApi({ http: makeHttp({ getJson: getJson as never }) });
  renderWithProviders(<BuildTimeline buildId={BUILD_ID} />, { api });
  return getJson;
}

describe("BuildTimeline", () => {
  it("lists every stored stage in order with its status in words and its counts", async () => {
    const getJson = renderTimeline();
    const list = await screen.findByRole("list", { name: "Build stages" });
    expect(list.tagName).toBe("OL");
    expect(getJson).toHaveBeenCalledWith(`/builds/${BUILD_ID}`);
    const stages = within(list).getAllByRole("listitem").filter((item) => item.classList.contains("build-stage"));
    expect(stages.map((item) => item.dataset.stage)).toEqual(["dataset", "traits", "narrative", "stored"]);
    expect(stages[0]).toHaveTextContent("Dataset read");
    expect(stages[0]).toHaveTextContent("Done");
    expect(stages[3]).toHaveTextContent("Failed");

    expect(stages[1]).toHaveTextContent("Suppressed small groups");
    expect(stages[1]).toHaveTextContent(/Kept\s*7/);
    expect(screen.getByText(/2 decision-model calls/)).toBeInTheDocument();
  });

  it("shows each summary sentence with its four checks and decision score", async () => {
    renderTimeline();
    const sentences = await screen.findByRole("list", { name: "Summary sentences and their checks" });
    const items = within(sentences).getAllByRole("listitem").filter((item) => item.classList.contains("build-sentence"));
    expect(items).toHaveLength(2);
    const firstChecks = within(items[0]!).getByRole("list", { name: "Checks for sentence 1" });
    expect(within(firstChecks).getAllByRole("listitem")).toHaveLength(4);
    expect(items[0]).toHaveTextContent("Decision score: 0.91");
    const secondChecks = within(items[1]!).getByRole("list", { name: "Checks for sentence 2" });
    expect(within(secondChecks).getAllByRole("listitem")[3]).toHaveTextContent("Claims supported: Failed");
    expect(items[1]).toHaveTextContent("Decision score: 0.20");
  });
});
