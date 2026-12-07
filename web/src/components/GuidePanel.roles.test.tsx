import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { Me, ProfileSummary } from "../api/types";
import { acceptedDataset, adminMe, analystMe, publishedSummary } from "../test/fixtures";
import { makeApi, renderWithProviders } from "../test/render";
import { DatasetExportLink } from "./DatasetExportLink";
import { GuidePanel } from "./GuidePanel";

const validated: ProfileSummary = {
  ...publishedSummary,
  id: "f0000000-0000-4000-8000-000000000002",
  status: "validated",
  created_at: "2026-01-07T10:00:00Z",
  published_at: null,
  published_by: null,
};
const failed: ProfileSummary = {
  ...validated,
  id: "f0000000-0000-4000-8000-000000000003",
  status: "failed_validation",
  created_at: "2026-01-08T10:00:00Z",
  holdout_passed: false,
};

const render = (me: Me, items: ProfileSummary[] = [publishedSummary]) =>
  renderWithProviders(<GuidePanel />, {
    api: makeApi({ me: () => Promise.resolve(me), listProfiles: () => Promise.resolve({ items }) }),
    path: "/customers",
  });

const stepIds = () =>
  within(screen.getByRole("list", { name: "Demo guide steps" }))
    .getAllByRole("listitem")
    .map((item) => item.getAttribute("data-testid"));
const step = (id: string) => screen.getByTestId(`guide-step-${id}`);
const summaryLink = () => within(step("summary")).getByRole("link", { name: "Take me there" });

beforeEach(() => {
  localStorage.clear();
});
afterEach(() => {
  localStorage.clear();
});

describe("GuidePanel for each role", () => {
  it("shows an analyst only the steps an analyst can do, counts out of those and says admins see more", async () => {
    render(analystMe);
    await screen.findByText("1 of 7 steps done");
    expect(stepIds()).toEqual([
      "guide-step-signed-in",
      "guide-step-summary",
      "guide-step-build-record",
      "guide-step-privacy-gate",
      "guide-step-live-build",
      "guide-step-experiments",
      "guide-step-other-tenant",
    ]);
    expect(screen.getByTestId("guide-role-note")).toHaveTextContent(
      "Admins see 2 more steps: exporting data and verifying the audit log.",
    );
    // Numbers follow the printed order, with no gap where the admin steps were.
    expect(within(step("live-build")).getByText("5.")).toBeInTheDocument();
  });

  it("shows an admin all nine steps and no note about more steps", async () => {
    render(adminMe);
    await screen.findByText("1 of 9 steps done");
    expect(stepIds()).toHaveLength(9);
    expect(step("export")).toBeInTheDocument();
    expect(step("audit-chain")).toBeInTheDocument();
    expect(screen.queryByTestId("guide-role-note")).not.toBeInTheDocument();
  });

  it("does not count an admin step ticked earlier in this browser in an analyst's progress", async () => {
    localStorage.setItem(
      "profile-workspace.demo-guide.v1",
      JSON.stringify({ done: ["export", "audit-chain"], collapsed: false }),
    );
    render(analystMe);
    expect(await screen.findByText("1 of 7 steps done")).toBeInTheDocument();
  });
});

describe("GuidePanel step 2 names the profile its link opens", () => {
  it("opens the published profile and says so", async () => {
    render(analystMe, [validated, publishedSummary]);
    await waitFor(() => {
      expect(summaryLink()).toHaveAttribute("href", `/profiles/${publishedSummary.id}`);
    });
    expect(step("summary")).toHaveTextContent("opens the profile marked Published");
  });

  it("says a tenant with nothing published opens a profile marked Validated", async () => {
    render(analystMe, [validated]);
    await waitFor(() => {
      expect(summaryLink()).toHaveAttribute("href", `/profiles/${validated.id}`);
    });
    expect(step("summary")).toHaveTextContent("marked Validated");
    expect(step("summary")).not.toHaveTextContent(/open the published profile/i);
  });

  it("prefers a validated profile to a newer one that failed its holdout test", async () => {
    render(analystMe, [failed, validated]);
    await waitFor(() => {
      expect(summaryLink()).toHaveAttribute("href", `/profiles/${validated.id}`);
    });
    expect(step("summary")).toHaveTextContent("marked Validated");
  });
});

describe("GuidePanel wording", () => {
  it("does not send a visitor to the Harbor tenant for the privacy gate", async () => {
    render(analystMe);
    await screen.findByText("1 of 7 steps done");
    expect(step("privacy-gate")).not.toHaveTextContent("Harbor");
    expect(step("privacy-gate")).toHaveTextContent("Each demo tenant lists an upload");
  });

  it("labels the tick box so it reads correctly done and not done", async () => {
    const user = userEvent.setup();
    render(adminMe);
    await screen.findByText("1 of 9 steps done");
    const item = step("export");
    const box = within(item).getByRole("checkbox", { name: "Mark as done: Export a dataset (admins)" });
    expect(item).not.toHaveTextContent(/Done\s*To do/);
    expect(within(item).getByText("Status: To do")).toBeInTheDocument();
    await user.click(box);
    expect(box).toBeChecked();
    expect(within(item).getByText("Status: Done")).toBeInTheDocument();
    expect(item).not.toHaveTextContent("To do");
  });
});

describe("DatasetExportLink", () => {
  it("has an accessible name that starts with its visible text", async () => {
    renderWithProviders(<DatasetExportLink dataset={acceptedDataset} />, { api: makeApi(), path: "/profiles" });
    const button = await screen.findByRole("button");
    expect(button).toHaveAccessibleName(`Export CSV of ${acceptedDataset.name}`);
    expect(button).not.toHaveAttribute("aria-label");
    expect(button).toHaveTextContent(/^Export CSV/);
  });
});
