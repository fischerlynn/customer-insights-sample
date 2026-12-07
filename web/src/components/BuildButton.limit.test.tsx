import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import { acceptedDataset, adminMe, publishedSummary } from "../test/fixtures";
import { makeApi, makeHttp, renderApp } from "../test/render";

const REFUSAL =
  "Daily decision-model limit reached: this build could need up to 14 calls, " +
  "but only 3 of 200 remain today (197 used). The allowance resets at 00:00 UTC.";

function refusedStream(): Response {
  const done = { status: "failed", profile_id: null, error: REFUSAL };
  return new Response(`event: done\ndata: ${JSON.stringify(done)}\n\n`, {
    headers: { "Content-Type": "text/event-stream" },
  });
}

function sentences(text: string): string[] {
  return text
    .split(/(?<=[.!?])\s+/)
    .map((sentence) => sentence.trim())
    .filter((sentence) => sentence !== "");
}

describe("a build refused for the daily limit", () => {
  it("is said once in its row, with the numbers and the reset in local time and UTC", async () => {
    const user = userEvent.setup();
    const postJson = vi.fn(() =>
      Promise.reject(
        new ApiError({
          status: 429,
          title: "Too Many Requests",
          detail: REFUSAL,
          requestId: "req-limit",
          retryAfterSeconds: 3600,
        }),
      ),
    );
    const api = makeApi({
      http: makeHttp({ postJson, fetchRaw: vi.fn(() => Promise.resolve(refusedStream())) }),
      me: () => Promise.resolve(adminMe),
      listDatasets: () => Promise.resolve({ items: [acceptedDataset] }),
      listProfiles: () => Promise.resolve({ items: [publishedSummary] }),
    });
    renderApp({ api, path: "/profiles" });

    const row = await screen.findByTestId("dataset-accepted");
    await user.click(within(row).getByRole("button", { name: "Build profile" }));
    const alert = await within(row).findByRole("alert");
    // Give the event stream time to report the failed build.
    await new Promise((resolve) => setTimeout(resolve, 50));

    const text = alert.textContent;
    expect(text).toMatch(/\b14\b/);
    expect(text).toMatch(/\b3 of the 200\b/);
    expect(text).toMatch(/resets at \d{1,2}:\d{2}.* your time .*\(\d{2}:\d{2} UTC\)/);
    expect(text).not.toMatch(/Too Many Requests/);

    const rowText = row.textContent;
    const said = sentences(rowText);
    expect(new Set(said).size).toBe(said.length);
    expect(rowText.match(/limit (has been )?reached/gi)).toHaveLength(1);
    expect(rowText.match(/resets?\b/gi)).toHaveLength(1);
    await waitFor(() => {
      expect(within(row).queryByText(/Build failed/)).not.toBeInTheDocument();
    });
  });
});
