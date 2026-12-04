import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TierBadge } from "./TierBadge";
import { TierLegend } from "./TierLegend";

describe("TierBadge", () => {
  it.each([
    ["computed", "Computed", /No model involved/],
    ["learned", "Learned", /beat a simple rule/],
    ["decision", "Decision", /decision model/],
    ["generated", "Generated", /language model/],
  ])("labels the %s tier and explains it", (tier, label, meaning) => {
    const { container } = render(<TierBadge tier={tier} method="m" />);
    const badge = container.querySelector(".tier");
    expect(badge).toHaveAttribute("data-tier", tier);
    expect(badge).toHaveTextContent(label);
    expect(badge?.getAttribute("title")).toMatch(meaning);
  });

  it("shows the method only when asked", () => {
    const { rerender, container } = render(<TierBadge tier="learned" method="logistic_regression" />);
    expect(container.querySelector(".tier__method")).toBeNull();
    rerender(<TierBadge tier="learned" method="logistic_regression" showMethod />);
    expect(container.querySelector(".tier__method")).toHaveTextContent("logistic_regression");
  });

  it("includes method and detail in the accessible description", () => {
    render(<TierBadge tier="computed" method="lift" detail="min_cell 10" />);
    expect(screen.getByText(/: Arithmetic, set logic or SQL\. No model involved\. lift min_cell 10/)).toBeInTheDocument();
  });

  it("marks an unrecognised tier instead of guessing", () => {
    const { container } = render(<TierBadge tier="magic" />);
    expect(container.querySelector(".tier")).toHaveAttribute("data-tier", "unknown");
    expect(container.querySelector(".tier__label")).toHaveTextContent("magic");
  });
});

describe("TierLegend", () => {
  it("lists all four tiers under the guiding rule", () => {
    render(<TierLegend />);
    expect(screen.getByRole("heading", { name: "Each tier must earn its place" })).toBeInTheDocument();
    for (const label of ["Computed", "Learned", "Decision", "Generated"]) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
  });
});
