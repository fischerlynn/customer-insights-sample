import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Evidence, Narrative } from "../api/types";
import { evidence, llmNarrative, rejectedNarrative } from "../test/fixtures";
import { evidenceAnchor, useEvidenceFocus, useEvidenceIndex } from "./evidence";
import { EvidenceList } from "./EvidenceList";
import { SummaryPanel } from "./SummaryPanel";

function Harness({ narrative, records = evidence }: { narrative: Narrative; records?: Evidence[] }) {
  const index = useEvidenceIndex(records);
  const { activeId, activate } = useEvidenceFocus();
  return (
    <>
      <SummaryPanel narrative={narrative} index={index} activeId={activeId} onCite={activate} />
      <EvidenceList evidence={records} numbers={index.numbers} activeId={activeId} />
    </>
  );
}

describe("SummaryPanel", () => {
  it("renders each claim with chips numbered after the evidence list", () => {
    render(<Harness narrative={llmNarrative} />);
    const claims = screen.getAllByRole("listitem").filter((item) => item.classList.contains("claim"));
    expect(claims).toHaveLength(2);
    expect(within(claims[0]!).getByRole("button", { name: "Show evidence 2: Bought in three or more categories" })).toBeVisible();
    const second = within(claims[1]!).getAllByRole("button");
    expect(second.map((button) => button.textContent)).toEqual(["4", "1"]);
  });

  it("activating a citation highlights, scrolls to and focuses the cited record", async () => {
    const user = userEvent.setup();
    render(<Harness narrative={llmNarrative} />);
    const record = document.getElementById(evidenceAnchor("e0000000-0000-4000-8000-000000000004"));
    expect(record).not.toHaveAttribute("data-active");

    const chip = screen.getByRole("button", { name: /Show evidence 4/ });
    await user.click(chip);

    expect(record).toHaveAttribute("data-active", "true");
    expect(record).toHaveAttribute("aria-current", "true");
    expect(record).toHaveFocus();
    expect(record?.scrollIntoView).toHaveBeenCalled();
    expect(chip).toHaveAttribute("aria-pressed", "true");
    expect(document.querySelectorAll(".evidence[data-active]")).toHaveLength(1);
  });

  it("is keyboard operable", async () => {
    const user = userEvent.setup();
    render(<Harness narrative={llmNarrative} />);
    screen.getByRole("button", { name: /Show evidence 2/ }).focus();
    await user.keyboard("{Enter}");
    expect(document.getElementById(evidenceAnchor("e0000000-0000-4000-8000-000000000002"))).toHaveFocus();
  });

  it("lists the validation checks with the tier that performed each", () => {
    render(<Harness narrative={llmNarrative} />);
    const table = screen.getByRole("table");
    const supported = within(table).getByRole("row", { name: /Claims supported/ });
    expect(supported.querySelector(".tier")).toHaveAttribute("data-tier", "decision");
    const shape = within(table).getByRole("row", { name: /Shape/ });
    expect(shape.querySelector(".tier")).toHaveAttribute("data-tier", "computed");
  });

  it("marks generated text and does not show a template notice", () => {
    const { container } = render(<Harness narrative={llmNarrative} />);
    expect(container.querySelector(".summary")).toHaveAttribute("data-source", "llm");
    expect(screen.queryByRole("note")).toBeNull();
    expect(screen.getByRole("heading", { name: "Written summary" }).parentElement?.querySelector(".tier")).toHaveAttribute(
      "data-tier",
      "generated",
    );
  });

  it("says when the model's text was rejected, and why", () => {
    render(<Harness narrative={rejectedNarrative} />);
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("The model’s text was rejected");
    expect(within(note).getByRole("list", { name: /Why the model’s text was rejected/ })).toHaveTextContent(
      "Claim 2 cites evidence that does not exist for this profile.",
    );
    const failed = screen.getByRole("row", { name: /Citations exist/ });
    expect(failed).toHaveTextContent("Failed");
  });

  it("says when model text was never requested", () => {
    const skipped: Narrative = {
      ...rejectedNarrative,
      provider: "stub",
      validation: { status: "skipped", checks: [], reasons: ["No citable evidence."] },
    };
    render(<Harness narrative={skipped} />);
    expect(screen.getByRole("note")).toHaveTextContent("Model text was never requested");
    expect(screen.getByRole("note")).toHaveTextContent("No citable evidence.");
  });

  it("flags a citation that has no record on the page instead of linking nowhere", () => {
    const orphan: Narrative = {
      ...llmNarrative,
      claims: [{ text: "Unbacked claim.", evidence_ids: ["e0000000-0000-4000-8000-0000000000ff"] }],
    };
    render(<Harness narrative={orphan} />);
    expect(screen.getByText("missing evidence")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Show evidence/ })).toBeNull();
  });
});
