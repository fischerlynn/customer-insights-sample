import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { AppRoutes } from "../App";
import { AppConfigProvider, parseConfig } from "../config";
import { adminMe, auditPage, publishedSummary } from "../test/fixtures";
import { makeApi, renderWithProviders } from "../test/render";
import { GuidePanel } from "./GuidePanel";

// An admin is shown every step; GuidePanel.roles.test.tsx covers what an analyst is shown.
const api = () =>
  makeApi({
    me: () => Promise.resolve(adminMe),
    listProfiles: () => Promise.resolve({ items: [publishedSummary] }),
  });

const steps = () => within(screen.getByRole("list", { name: "Demo guide steps" })).getAllByRole("listitem");
const step = (id: string) => screen.getByTestId(`guide-step-${id}`);
const tick = (id: string) => within(step(id)).getByRole("checkbox");

beforeEach(() => {
  localStorage.clear();
});
afterEach(() => {
  localStorage.clear();
});

describe("GuidePanel", () => {
  it("renders nine labelled steps, each with a claim, a link there and the not-proof note", async () => {
    renderWithProviders(<GuidePanel />, { api: api(), path: "/customers" });
    const panel = screen.getByRole("complementary", { name: "Demo guide" });
    expect(panel).not.toHaveAttribute("role", "dialog");
    expect(panel).toHaveTextContent("None of this is strict proof");
    expect(panel).toHaveTextContent("run the public repository locally");
    expect(steps()).toHaveLength(9);
    for (const item of steps()) {
      expect(item).toHaveTextContent("Claim:");
      expect(within(item).getByRole("link", { name: "Take me there" })).toBeInTheDocument();
    }
    // Links to the published profile once the list has loaded.
    const profilePath = `/profiles/${publishedSummary.id}`;
    await waitFor(() => {
      expect(within(step("summary")).getByRole("link", { name: "Take me there" })).toHaveAttribute("href", profilePath);
    });
    expect(within(step("build-record")).getByRole("link")).toHaveAttribute("href", `${profilePath}#build-timeline-heading`);
    expect(within(step("audit-chain")).getByRole("link")).toHaveAttribute("href", "/admin/audit");
  });

  it("collapses and expands, and remembers it", async () => {
    const user = userEvent.setup();
    const first = renderWithProviders(<GuidePanel />, { api: api(), path: "/customers" });
    const toggle = screen.getByRole("button", { name: "Hide guide" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.click(toggle);
    expect(screen.getByRole("button", { name: "Show guide" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("list", { name: "Demo guide steps" })).not.toBeInTheDocument();
    first.unmount();

    renderWithProviders(<GuidePanel />, { api: api(), path: "/customers" });
    await user.click(screen.getByRole("button", { name: "Show guide" }));
    expect(screen.getByRole("list", { name: "Demo guide steps" })).toBeVisible();
  });

  it("ticks steps from app state and by hand, and keeps the progress", async () => {
    const user = userEvent.setup();
    const first = renderWithProviders(<GuidePanel />, { api: api(), path: `/profiles/${publishedSummary.id}` });
    // Account loaded and a profile open: both tick themselves.
    await screen.findByText("2 of 9 steps done");
    expect(tick("signed-in")).toBeChecked();
    expect(tick("summary")).toBeChecked();
    expect(tick("export")).not.toBeChecked();
    expect(step("export")).toHaveTextContent("To do");

    await user.click(within(step("export")).getByLabelText(/Mark as done/));
    expect(tick("export")).toBeChecked();
    expect(step("export")).toHaveTextContent("Done");
    first.unmount();

    renderWithProviders(<GuidePanel />, { api: api(), path: "/customers" });
    expect(screen.getByText("3 of 9 steps done")).toBeInTheDocument();
    await user.click(tick("export"));
    expect(screen.getByText("2 of 9 steps done")).toBeInTheDocument();
  });

  it("is reachable by keyboard and does not trap focus", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <>
        <button type="button">Before</button>
        <GuidePanel />
        <button type="button">After</button>
      </>,
      // The account never loads here, so no step ticks itself while keys are pressed.
      { api: makeApi({ me: () => new Promise(() => undefined), listProfiles: () => new Promise(() => undefined) }), path: "/customers" },
    );
    await user.tab();
    expect(screen.getByRole("button", { name: "Before" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Hide guide" })).toHaveFocus();
    await user.tab();
    expect(within(step("signed-in")).getByRole("link", { name: "Take me there" })).toHaveFocus();
    await user.tab();
    expect(tick("signed-in")).toHaveFocus();
    await user.keyboard(" ");
    expect(tick("signed-in")).toBeChecked();

    // Tabbing on leaves the panel for the page after it, and Shift+Tab leaves it backwards.
    const remaining = 8 * 2 + 1; // the other steps' link and tick, then "Clear progress"
    for (let i = 0; i <= remaining; i += 1) await user.tab();
    expect(screen.getByRole("button", { name: "After" })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Hide guide" }));
    await user.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Before" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Before" })).toHaveFocus();
  });

  it("is mounted in the shell only when demo_guide is on, and ticks the audit step when the chain verifies", async () => {
    const user = userEvent.setup();
    const config = (demo_guide: boolean) =>
      parseConfig({
        oidc: { authority: "http://localhost:9000", client_id: "insights-web", scope: "openid" },
        api_base: "/api/v1",
        demo_guide,
      });
    const adminApi = makeApi({
      me: () => Promise.resolve(adminMe),
      listProfiles: () => Promise.resolve({ items: [publishedSummary] }),
      listAudit: () => Promise.resolve(auditPage),
      verifyAudit: () => Promise.resolve({ valid: true, entries: 2, first_invalid_seq: null }),
    });

    const off = renderWithProviders(
      <AppConfigProvider value={config(false)}>
        <AppRoutes />
      </AppConfigProvider>,
      { api: adminApi, path: "/admin/audit" },
    );
    expect(await screen.findByRole("heading", { level: 1, name: "Audit log" })).toBeInTheDocument();
    expect(screen.queryByRole("complementary", { name: "Demo guide" })).not.toBeInTheDocument();
    off.unmount();

    renderWithProviders(
      <AppConfigProvider value={config(true)}>
        <AppRoutes />
      </AppConfigProvider>,
      { api: adminApi, path: "/admin/audit" },
    );
    await screen.findByRole("heading", { level: 1, name: "Audit log" });
    expect(screen.getByRole("complementary", { name: "Demo guide" })).toBeInTheDocument();
    expect(tick("audit-chain")).not.toBeChecked();
    await user.click(screen.getByRole("button", { name: "Verify chain" }));
    await screen.findByText("Chain valid");
    expect(tick("audit-chain")).toBeChecked();
  });
});
