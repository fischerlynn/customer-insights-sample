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
  decision_calls_today: 198,
  decision_daily_limit: 200,
  restore_affordable: false,
};

const resetResult: WorkspaceResetResult = {
  deleted: { datasets: 2, transactions: 900, profiles: 1, builds: 1 },
};

function renderWorkspace(workspace: Workspace) {
  const postJson = vi.fn<(path: string, body?: unknown) => WorkspaceResetResult>(() => resetResult);
  // ApiHttp's methods are generic; these stubs answer the workspace calls.
  const http = makeHttp({
    getJson: <T,>() => Promise.resolve(workspace as T),
    postJson: <T,>(path: string, body?: unknown) => Promise.resolve(postJson(path, body) as T),
  });
  renderApp({ api: makeApi({ me: () => Promise.resolve(adminMe), http }), path: "/admin/workspace" });
  return postJson;
}

describe("WorkspacePage when a restore does not fit today's allowance", () => {
  it("explains the demo data could not be restored until 00:00 UTC and needs an extra confirmation", async () => {
    const user = userEvent.setup();
    const postJson = renderWorkspace(harbor);

    const warning = await screen.findByTestId("restore-unaffordable");
    expect(warning).toHaveTextContent("could not be restored until 00:00 UTC");

    const button = screen.getByRole("button", { name: "Reset workspace" });
    await user.type(screen.getByLabelText("Type harbor to confirm"), "harbor");
    expect(button).toBeDisabled();

    const accept = screen.getByRole("checkbox", {
      name: "I understand the demo data cannot be restored until 00:00 UTC",
    });
    expect(accept).toHaveAccessibleDescription(/could not be restored until 00:00 UTC/);
    await user.click(accept);
    expect(button).toBeEnabled();
    await user.click(accept);
    expect(button).toBeDisabled();
    await user.click(accept);
    await user.click(button);

    expect(postJson).toHaveBeenCalledWith("/workspace/reset", { confirm: "harbor" });
    expect(await screen.findByTestId("workspace-outcome")).toHaveTextContent("Workspace reset.");
  });

  it("disables restoring an empty workspace and says when it can be restored", async () => {
    renderWorkspace({ ...harbor, counts: { datasets: 0, profiles: 0, builds: 0 } });

    const restore = await screen.findByRole("button", { name: "Restore demo data" });
    expect(restore).toBeDisabled();
    expect(restore).toHaveAccessibleDescription(/after 00:00 UTC/);
  });

  it("needs no extra confirmation when a restore fits the allowance", async () => {
    const user = userEvent.setup();
    renderWorkspace({ ...harbor, decision_calls_today: 12, restore_affordable: true });

    const button = await screen.findByRole("button", { name: "Reset workspace" });
    expect(screen.queryByTestId("restore-unaffordable")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Type harbor to confirm"), "harbor");
    expect(button).toBeEnabled();
  });

  it("never asks for the extra confirmation in a workspace that is not a demo", async () => {
    renderWorkspace({ ...harbor, slug: "ledger", name: "Ledger", is_demo: false });

    await screen.findByRole("button", { name: "Reset workspace" });
    expect(screen.queryByTestId("restore-unaffordable")).not.toBeInTheDocument();
  });
});
