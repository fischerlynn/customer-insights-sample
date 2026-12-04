import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { customerDetail, evidence } from "../test/fixtures";
import { evidenceAnchor } from "./evidence";
import { InsightPanel } from "./InsightPanel";

describe("InsightPanel", () => {
  it("shows the score, band and computed provenance", () => {
    render(<InsightPanel insight={customerDetail.insight} />);
    expect(screen.getByTestId("insight-score")).toHaveTextContent("67");
    expect(screen.getByText("High fit")).toBeInTheDocument();
    const heading = screen.getByRole("heading", { name: "Profile fit" });
    expect(heading.parentElement?.querySelector(".tier")).toHaveAttribute("data-tier", "computed");
  });

  it("lists claims with citations and the cited evidence records", async () => {
    const user = userEvent.setup();
    render(<InsightPanel insight={customerDetail.insight} />);
    expect(screen.getByText(/like 62% of valuable customers/)).toBeInTheDocument();

    const record = document.getElementById(evidenceAnchor(evidence[1]!.id));
    expect(record).not.toBeNull();
    expect(within(record!).getByText("Bought in three or more categories")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Show evidence 1: Bought in three or more categories" }));
    expect(record).toHaveAttribute("data-active", "true");
    expect(record).toHaveFocus();
  });

  it("shows suppressed cited evidence without values", () => {
    const insight = { ...customerDetail.insight, claims: [], cited_evidence: [evidence[2]!] };
    render(<InsightPanel insight={insight} />);
    expect(screen.getByText("withheld: group too small")).toBeInTheDocument();
    expect(screen.getByText("No statements for this customer.")).toBeInTheDocument();
  });
});
