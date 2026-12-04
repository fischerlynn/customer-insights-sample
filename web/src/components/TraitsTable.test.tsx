import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { traits } from "../test/fixtures";
import { TraitsTable } from "./TraitsTable";

describe("TraitsTable", () => {
  it("uses proper column and row headers", () => {
    render(<TraitsTable traits={traits} />);
    const headers = screen.getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual(["Trait", "Valuable", "Everyone", "Lift", "Group sizesvaluable / all", "Tier"]);
    expect(screen.getByRole("rowheader", { name: /Bought in three or more categories/ })).toBeInTheDocument();
  });

  it("shows shares, lift as number and bar, and group sizes for a reported trait", () => {
    render(<TraitsTable traits={traits} />);
    const row = screen.getByRole("row", { name: /Bought in three or more categories/ });
    expect(row).toHaveTextContent("62.0%");
    expect(row).toHaveTextContent("21.0%");
    expect(row).toHaveTextContent("×2.95");
    expect(row).toHaveTextContent("387 / 655");
    expect(row.querySelector(".lift__bar")).not.toBeNull();
  });

  it("shows a suppressed trait as withheld, with no numbers at all", () => {
    render(<TraitsTable traits={traits} />);
    const row = screen.getByRole("row", { name: /Ordered through the phone channel/ });
    expect(within(row).getByText("withheld: group too small")).toBeInTheDocument();
    expect(row.querySelector(".lift")).toBeNull();
    const cells = within(row).getAllByRole("cell");
    const numericText = cells
      .filter((cell) => !cell.querySelector(".tier"))
      .map((cell) => cell.textContent)
      .join(" ");
    expect(numericText).not.toMatch(/\d/);
  });

  it("does not leak numbers even if a suppressed row arrives with values", () => {
    const leaky = { ...traits[1]!, share_valuable: 0.5, share_all: 0.1, lift: 5, n_valuable: 3, n_all: 4 };
    render(<TraitsTable traits={[leaky]} />);
    const row = screen.getByRole("row", { name: /Ordered through the phone channel/ });
    expect(row).not.toHaveTextContent("50.0%");
    expect(row).not.toHaveTextContent("×5.00");
    expect(row).toHaveTextContent("withheld: group too small");
  });

  it("explains an empty profile", () => {
    render(<TraitsTable traits={[]} />);
    expect(screen.getByText("This profile has no traits.")).toBeInTheDocument();
  });
});
