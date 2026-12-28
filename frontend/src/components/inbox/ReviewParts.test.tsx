import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { components } from "../../api/schema";
import { formatDayMonth } from "../../lib/istDate";
import {
  FigureRow,
  splitOwnTitle,
  TextWithLinks,
  titleSaysOperation,
  TotalsImpact,
  WebLink,
} from "./ReviewParts";

type Impact = components["schemas"]["ReviewOverallImpactDto"];

const impact = (changes: Partial<Impact>): Impact => ({
  holdings_affected: 1,
  before_cost: "1000.00",
  after_cost: "1000.00",
  delta_cost: "0.00",
  before_realized_gain: "0.00",
  after_realized_gain: "0.00",
  delta_realized_gain: "0.00",
  before_estimated_tax: "0.00",
  after_estimated_tax: "0.00",
  delta_estimated_tax: "0.00",
  affected_fys: [],
  has_incomplete_gains: false,
  ...changes,
});

const totals = (changes: Partial<Impact>) =>
  render(<TotalsImpact impact={impact(changes)} accounts={undefined} privacy={false} />).container
    .textContent;

describe("TotalsImpact", () => {
  it("says in a sentence which totals stay the same", () => {
    expect(totals({})).toContain("Cost (₹1,000), realized gains and estimated tax stay the same.");
  });

  it("never calls a total it doesn't know unchanged, or ₹0", () => {
    const shown = totals({ before_cost: null, after_cost: null, delta_cost: null });
    expect(shown).toContain("Cost basis");
    expect(shown).toContain("—");
    expect(shown).toContain("Realized gains and estimated tax stay the same.");
    expect(shown).not.toContain("₹0");
  });

  it("shows a total that becomes known or unknown as a change", () => {
    expect(totals({ before_cost: null, delta_cost: null })).toContain("Now known");
    expect(totals({ after_cost: null, delta_cost: null })).toContain("No longer known");
  });
});

describe("splitOwnTitle", () => {
  const title = "Sample Industries Ltd: Bonus 1:10 (2026-12-22)";

  it("takes Chavanni's own title apart", () => {
    expect(splitOwnTitle({ producer: "builtin:corporate_actions", title })).toEqual({
      company: "Sample Industries Ltd",
      action: "Bonus 1:10",
      day: formatDayMonth("2026-12-22"),
    });
  });

  it("leaves a title that an app or plugin wrote as it is", () => {
    expect(splitOwnTitle({ producer: "mcp_token:1", title })).toBeNull();
    expect(splitOwnTitle({ producer: "plugin:sample", title })).toBeNull();
  });
});

describe("titleSaysOperation", () => {
  const says = (action: string, description: string) =>
    titleSaysOperation(`Sample Industries Ltd: ${action} (2026-12-22)`, description);

  it("finds the same ratio or new ISIN on the same day", () => {
    expect(says("Bonus 1:10", "Bonus INE000X01010 (1 for 10) on 2026-12-22")).toBe(true);
    expect(says("Split 10:1", "Split INE000X01010 (10:1) on 2026-12-22")).toBe(true);
    expect(
      says("ISIN change -> INE000X01028", "ISIN change INE000X01010 → INE000X01028 on 2026-12-22")
    ).toBe(true);
  });

  it("doesn't take a title for the whole story when a detail is missing or differs", () => {
    expect(says("ISIN change", "ISIN change INE000X01010 → INE000X01028 on 2026-12-22")).toBe(false);
    expect(says("Split 10:1", "Split INE000X01010 (5:1) on 2026-12-22")).toBe(false);
    expect(says("Split 10:1", "Split INE000X01010 (10:1) on 2026-12-23")).toBe(false);
    expect(says("Split 2:1 or Bonus 1:1", "Split INE000X01010 (2:1) on 2026-12-22")).toBe(false);
    expect(says("Demerger", "Demerger INE000X01010 → Sample Two (1:1) on 2026-12-22")).toBe(false);
  });
});

describe("WebLink", () => {
  it("doesn't show a PAN from its address on hover", () => {
    const { container } = render(
      <WebLink href="https://example.org/ABCDE1234F/notice">Notice</WebLink>
    );
    expect(container.querySelector("[title]")).toBeNull();
  });
});

describe("TextWithLinks", () => {
  it("masks a PAN in the words, and still links to the right address", () => {
    const { container } = render(
      <TextWithLinks text="For ABCDE1234F, see https://example.org/ABCDE1234F" />
    );
    expect(container.textContent).not.toContain("ABCDE1234F");
    expect(screen.getByRole("link").getAttribute("href")).toBe("https://example.org/ABCDE1234F");
  });

  it("links a web address without the full stop after it, and changes no words", () => {
    const text = "See https://example.org/filing/88. Then approve.";
    const { container } = render(<TextWithLinks text={text} />);
    expect(container.textContent).toBe(text);
    expect(screen.getByRole("link").getAttribute("href")).toBe("https://example.org/filing/88");
  });

  it("doesn't link anything but http and https", () => {
    render(<TextWithLinks text="javascript:alert(1) file:///etc/hosts" />);
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("FigureRow", () => {
  it("names each changed field and keeps a value that isn't known apart from zero", () => {
    render(
      <ul>
        <FigureRow
          name="Sample Industries"
          changes={[
            { field: "employer_tax_inr_per_share", before: "—", after: "5,732.75" },
            { field: "fees", before: "0", after: "25", derived: true },
          ]}
        />
      </ul>
    );
    expect(screen.getByText("Employer tax per share").parentElement!.textContent).toBe(
      "Employer tax per share—→5,732.75"
    );
    expect(screen.getByText("(derived)")).toBeTruthy();
  });
});
