import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Promising } from "../api/types";
import { profileDetail } from "../test/fixtures";
import { PromisingCard } from "./PromisingCard";

const index = { numbers: new Map<string, number>(), labels: new Map<string, string>() };

function card(promising: Promising) {
  render(
    <PromisingCard
      promising={promising}
      index={index}
      onCite={() => {
        /* not under test */
      }}
    />,
  );
  return screen.getByText(/is used\./, { selector: ".gate__statement" });
}

const ruleKept: Promising = {
  ...profileDetail.promising,
  method: "computed",
  margin_required: 0.1,
  baseline: { name: "recency_frequency_spend_rule", precision_at_k: 0.4 },
  challenger: { name: "logistic_regression", precision_at_k: 0.42, brier: 0.15 },
  reason: "Model precision 0.42 vs rule 0.40 (+5%); it does not clear the required 10% margin, so the simpler rule is used.",
};

describe("PromisingCard", () => {
  it("states the gain and the required margin both relative to the rule's precision", () => {
    const statement = card(ruleKept);
    expect(statement).toHaveTextContent(
      "The rule is used. The learned model's precision was 5% higher than the rule's, short of the required margin of at least 10% higher than the rule's, so it did not earn its place.",
    );
    expect(statement.textContent).not.toMatch(/pts|points/);
    // The sentence below gives the same two numbers.
    expect(screen.getByText(/^Model precision/)).toHaveTextContent("(+5%)");
    expect(screen.getByText(/^Model precision/)).toHaveTextContent("required 10% margin");
  });

  it("says by how much, relative to the rule, the learned model cleared the margin", () => {
    const statement = card({
      ...profileDetail.promising,
      method: "learned",
      margin_required: 0.1,
      baseline: { name: "recency_frequency_spend_rule", precision_at_k: 0.32 },
      challenger: { name: "logistic_regression", precision_at_k: 0.4, brier: 0.14 },
    });
    // (0.40 - 0.32) / 0.32 = 25%, not 8 points.
    expect(statement).toHaveTextContent(
      "The learned model is used. Its precision was 25% higher than the rule's, clearing the required margin of at least 10% higher than the rule's.",
    );
  });

  it("says when the learned model did worse than the rule", () => {
    const statement = card({
      ...ruleKept,
      challenger: { name: "logistic_regression", precision_at_k: 0.3, brier: 0.2 },
    });
    expect(statement).toHaveTextContent("precision was 25% lower than the rule's");
  });

  it("does not invent a comparison when no model was fitted", () => {
    const statement = card({
      ...ruleKept,
      challenger: { name: "logistic_regression", precision_at_k: 0, brier: null },
    });
    expect(statement).toHaveTextContent("The rule is used. No learned model was fitted");
    expect(statement.textContent).not.toMatch(/\d/);
  });
});
