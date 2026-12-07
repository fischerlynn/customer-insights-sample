import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Workspace, WorkspaceResetResult } from "../api/workspace";
import { adminMe } from "../test/fixtures";
import { makeApi, makeHttp, renderApp } from "../test/render";

const harbor: Workspace = {
  slug: "harbor",
  name: "Harbor Demo Travel",
  is_demo: true,
  counts: { datasets: 2, profiles: 1, builds: 1 },
  decision_calls_today: 12,
  decision_daily_limit: 200,
  restore_affordable: true,
};

describe("WorkspacePage", () => {
  it("resets only after the slug is typed, and announces the result", async () => {
    const user = userEvent.setup();
    const resetResult: WorkspaceResetResult = {
      deleted: { datasets: 2, transactions: 900, profiles: 1, builds: 1 },
    };
    const postJson = vi.fn<(path: string, body?: unknown) => WorkspaceResetResult>(() => resetResult);
    // ApiHttp's methods are generic; these stubs answer the workspace calls.
    const http = makeHttp({
      getJson: <T,>() => Promise.resolve(harbor as T),
      postJson: <T,>(path: string, body?: unknown) => Promise.resolve(postJson(path, body) as T),
    });
    const api = makeApi({ me: () => Promise.resolve(adminMe), http });
    renderApp({ api, path: "/admin/workspace" });

    expect(await screen.findByText("12 of 200 decision-model calls used today", { exact: false })).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Reset workspace" });
    expect(button).toBeDisabled();
    expect(screen.getByRole("button", { name: "Restore demo data" })).toBeDisabled();

    const input = screen.getByLabelText("Type harbor to confirm");
    await user.type(input, "harbo");
    expect(button).toBeDisabled();
    await user.type(input, "r");
    expect(button).toBeEnabled();
    await user.click(button);

    expect(postJson).toHaveBeenCalledWith("/workspace/reset", { confirm: "harbor" });
    expect(await screen.findByTestId("workspace-outcome")).toHaveTextContent(
      "Workspace reset. Deleted 2 datasets (900 transactions), 1 profile and 1 build.",
    );
  });
});
