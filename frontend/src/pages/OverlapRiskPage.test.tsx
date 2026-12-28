import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../api/schema";
import { OverlapRiskPage } from "./OverlapRiskPage";

vi.mock("../charts/LedgerChart", () => ({ LedgerChart: () => null }));

type LookThroughResponse = components["schemas"]["LookThroughResponse"];
type PlanAuditRowDto = components["schemas"]["PlanAuditRowDto"];

const fund = (instrument_id: number, plan_type: string, market_value: string | null): PlanAuditRowDto => ({
  instrument_id,
  scheme_name: `Sample Fund ${instrument_id}`,
  isin: null,
  plan_type,
  market_value,
  ter: null,
  regular_ter: null,
  direct_ter: null,
  ter_date: null,
  estimated_annual_drag: null,
  cost_note: null,
});

function lookThrough(plan: Partial<LookThroughResponse>): LookThroughResponse {
  return {
    base_description: "",
    coverage_description: "",
    stock_pct_base: "",
    total_value: "1000.00",
    covered_value: "0.00",
    uncovered_value: "1000.00",
    coverage_pct: "0.0",
    not_in_shares_value: "0.00",
    coverage_quality: { state: "exact", label: "Exact", note: null, link_path: null, reasons: [] },
    effective_stocks: null,
    top_10_concentration_pct: null,
    underlying_stocks: [],
    funds: [],
    uncovered_holdings: [],
    overlap_matrix: [],
    asset_allocation: [],
    sector_allocation: [],
    market_cap_allocation: [],
    plan_audit: [],
    regular_plan_value: "0.00",
    estimated_annual_commission_drag: null,
    all_direct: false,
    plan_audit_notes: [],
    expense_ratio_source: null,
    ...plan,
  };
}

const page = (plan: Partial<LookThroughResponse>) =>
  render(<OverlapRiskPage data={lookThrough(plan)} privacy={false} themeKey="light" />);

describe("OverlapRiskPage plan audit", () => {
  it("shows no yearly cost, what is unknown and which funds have no price", () => {
    page({
      plan_audit: [fund(1, "regular", null), fund(2, "unknown", "1000.00")],
      regular_plan_value: null,
      plan_audit_notes: ["Expense ratios are missing.", "1 fund has no price."],
    });

    expect(screen.queryByText(/All Direct|Switching|10-yr/)).toBeNull();
    expect(screen.getAllByText("Expense ratios are missing.")).toHaveLength(2);
    expect(screen.getByText("1 fund has no price.")).toBeTruthy();
    const unpriced = screen.getByRole("row", { name: /Sample Fund 1/ });
    expect(unpriced.textContent).toContain("Regular");
    expect(unpriced.textContent).not.toContain("₹");
    expect(screen.getByRole("row", { name: /Sample Fund 2/ }).textContent).toContain("Unknown");
  });

  it("shows a partial yearly cost with each fund's ratios, date, reason and the source", () => {
    page({
      plan_audit: [
        {
          ...fund(1, "regular", "100000.00"),
          ter: "1.2",
          regular_ter: "1.2",
          direct_ter: "0.6",
          ter_date: "2000-12-24",
          estimated_annual_drag: "600.00",
        },
        { ...fund(2, "regular", "5000.00"), cost_note: "No published expense ratio." },
      ],
      estimated_annual_commission_drag: "600.00",
      plan_audit_notes: ["The yearly extra cost leaves out 1 Regular fund. The table says why."],
      expense_ratio_source: {
        name: "Sample source",
        url: "https://example.com/ratios",
        oldest_date: "2000-12-24",
        newest_date: "2000-12-24",
      },
    });

    const known = screen.getByRole("row", { name: /Sample Fund 1/ });
    expect(known.textContent).toContain("1.2%");
    expect(known.textContent).toContain("0.6%");
    expect(known.textContent).toContain("24 Dec 2000");
    expect(known.textContent).toContain("₹600");
    const unknown = screen.getByRole("row", { name: /Sample Fund 2/ });
    expect(unknown.textContent).toContain("—");
    expect(unknown.textContent).toContain("No published expense ratio.");
    expect(screen.getAllByText(/leaves out 1 Regular fund/)).toHaveLength(2);
    const link = screen.getByRole("link", { name: "Sample source" });
    expect(link.getAttribute("href")).toBe("https://example.com/ratios");
    expect(link.getAttribute("rel")).toBe("noreferrer");
    expect(screen.queryByText(/All Direct/)).toBeNull();
  });

  it("says All Direct only when the figures say every fund is Direct", () => {
    page({
      plan_audit: [fund(1, "direct", "1000.00")],
      all_direct: true,
      estimated_annual_commission_drag: "0.00",
    });

    expect(screen.getByText(/All Direct/)).toBeTruthy();
  });

  it("shows a zero cost of equal ratios without calling the funds Direct", () => {
    page({
      plan_audit: [
        { ...fund(1, "regular", "1000.00"), regular_ter: "0.5", direct_ter: "0.5", estimated_annual_drag: "0.00" },
      ],
      estimated_annual_commission_drag: "0.00",
    });

    expect(screen.getByRole("row", { name: /Sample Fund 1/ }).textContent).toContain("₹0");
    expect(screen.queryByText(/All Direct/)).toBeNull();
  });

  it("has no plan table or All Direct claim without mutual funds", () => {
    page({});

    expect(screen.getByText("No mutual funds")).toBeTruthy();
    expect(screen.queryByText(/All Direct/)).toBeNull();
    expect(screen.queryByText("Direct vs Regular Plan Audit")).toBeNull();
  });
});

describe("OverlapRiskPage holdings without a value", () => {
  it("counts a missing price apart from a missing exchange rate", () => {
    const uncovered = (instrument_id: number, reason_code: string) =>
      ({
        instrument_id,
        name: `Sample Share ${instrument_id}`,
        kind: "equity",
        value: null,
        reason_code,
      }) as unknown as LookThroughResponse["uncovered_holdings"][number];
    const { container } = page({
      uncovered_holdings: [
        uncovered(1, "price_missing"),
        uncovered(2, "price_missing"),
        uncovered(3, "fx_rate_missing"),
      ],
    });

    expect(container.textContent).toContain("+ 2 with no price (value unknown)");
    expect(container.textContent).toContain("+ 1 with no exchange rate (value unknown)");
  });
});

describe("OverlapRiskPage pairwise overlap views", () => {
  it("defaults to Matrix view and toggles to ranked Top pairs", () => {
    page({
      overlap_matrix: [
        {
          scheme_a_id: 1,
          scheme_a_name: "Alpha Flexi Cap",
          scheme_b_id: 1,
          scheme_b_name: "Alpha Flexi Cap",
          overlap_pct: "100.0",
          common_stocks: 10,
        },
        {
          scheme_a_id: 1,
          scheme_a_name: "Alpha Flexi Cap",
          scheme_b_id: 2,
          scheme_b_name: "Beta Nifty ETF",
          overlap_pct: "45.0",
          common_stocks: 5,
        },
        {
          scheme_a_id: 1,
          scheme_a_name: "Alpha Flexi Cap",
          scheme_b_id: 3,
          scheme_b_name: "Gamma Midcap Fund",
          overlap_pct: "25.0",
          common_stocks: 3,
        },
        {
          scheme_a_id: 2,
          scheme_a_name: "Beta Nifty ETF",
          scheme_b_id: 3,
          scheme_b_name: "Gamma Midcap Fund",
          overlap_pct: "10.0",
          common_stocks: 1,
        },
      ],
    });

    expect(screen.getByText("Fund & ETF Pairwise Overlap (Σ min(wA, wB))")).toBeTruthy();
    expect(screen.queryByTestId("overlap-pairs-table")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Top pairs" }));
    const pairsTable = screen.getByTestId("overlap-pairs-table");
    const rows = pairsTable.querySelectorAll("tbody tr");
    expect(rows).toHaveLength(3);
    expect(rows[0].textContent).toContain("Beta Nifty ETF");
    expect(rows[0].textContent).toContain("45.0%");
    expect(rows[0].textContent).toContain("5");
    expect(rows[1].textContent).toContain("25.0%");
    expect(rows[2].textContent).toContain("10.0%");

    fireEvent.click(screen.getByRole("button", { name: "Matrix" }));
    expect(screen.queryByTestId("overlap-pairs-table")).toBeNull();
  });

  it("omits the view toggle when no distinct pairs overlap", () => {
    page({
      overlap_matrix: [
        {
          scheme_a_id: 1,
          scheme_a_name: "Alpha Flexi Cap",
          scheme_b_id: 1,
          scheme_b_name: "Alpha Flexi Cap",
          overlap_pct: "100.0",
          common_stocks: 10,
        },
        {
          scheme_a_id: 1,
          scheme_a_name: "Alpha Flexi Cap",
          scheme_b_id: 2,
          scheme_b_name: "Beta Gold-Free ETF",
          overlap_pct: "0.0",
          common_stocks: 0,
        },
      ],
    });

    expect(screen.getByText("Fund & ETF Pairwise Overlap (Σ min(wA, wB))")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Top pairs" })).toBeNull();
  });
});

describe("OverlapRiskPage per-company source breakdown", () => {
  const sampleStocks: LookThroughResponse["underlying_stocks"] = [
    {
      isin: "INE040A01034",
      name: "HDFC Bank Ltd",
      sector: "Financial Services",
      market_cap: "Large Cap",
      direct_value: "1000.00",
      fund_value: "2500.00",
      total_value: "3500.00",
      direct_pct: "28.6",
      fund_pct: "71.4",
      total_pct: "100.0",
      via_names: ["Alpha Flexi Cap"],
      no_isin: false,
      note: null,
      sources: [
        {
          source_kind: "fund",
          instrument_id: 10,
          name: "Alpha Flexi Cap",
          value: "2500.00",
          pct_of_company: "71.4",
        },
        {
          source_kind: "direct",
          instrument_id: 1,
          name: "HDFC Bank Ltd",
          value: "1000.00",
          pct_of_company: "28.6",
        },
      ],
    },
  ];

  it("expands and collapses a company row via an accessible disclosure button and masks rupee amounts in privacy mode", () => {
    const stocksWithoutSources: LookThroughResponse["underlying_stocks"] = [
      ...sampleStocks,
      {
        isin: "INE002A01018",
        name: "Reliance Industries Ltd",
        sector: "Energy",
        market_cap: "Large Cap",
        direct_value: "500.00",
        fund_value: "0.00",
        total_value: "500.00",
        direct_pct: "100.0",
        fund_pct: "0.0",
        total_pct: "100.0",
        via_names: [],
        no_isin: false,
        note: null,
        sources: [],
      },
    ];
    const { rerender } = render(
      <OverlapRiskPage
        data={lookThrough({ underlying_stocks: stocksWithoutSources })}
        privacy={false}
        themeKey="light"
      />
    );

    const toggle = screen.getByRole("button", { name: "HDFC Bank Ltd" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(toggle.getAttribute("aria-controls")).toBeNull();
    expect(screen.queryByRole("button", { name: "Reliance Industries Ltd" })).toBeNull();
    expect(screen.queryByTestId("company-source-breakdown")).toBeNull();

    fireEvent.click(toggle);
    const breakdown = screen.getByTestId("company-source-breakdown");
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(toggle.getAttribute("aria-controls")).toBe(breakdown.id);
    expect(breakdown.textContent).toContain("Alpha Flexi Cap");
    expect(breakdown.textContent).toContain("Direct holding");
    expect(breakdown.textContent).toContain("₹2,500.00");
    expect(breakdown.textContent).toContain("₹1,000.00");
    expect(breakdown.textContent).toContain("71.4% of exposure");

    rerender(
      <OverlapRiskPage
        data={lookThrough({ underlying_stocks: stocksWithoutSources })}
        privacy={true}
        themeKey="light"
      />
    );
    expect(screen.getByRole("button", { name: "HDFC Bank Ltd" }).getAttribute("aria-expanded")).toBe("true");
    const masked = screen.getByTestId("company-source-breakdown");
    expect(masked.textContent).not.toMatch(/₹\d/);
    expect(masked.textContent).toContain("71.4% of exposure");

    fireEvent.click(screen.getByRole("button", { name: "HDFC Bank Ltd" }));
    expect(screen.getByRole("button", { name: "HDFC Bank Ltd" }).getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByTestId("company-source-breakdown")).toBeNull();
  });

  it("clears positional expansion for no-ISIN rows on dataset refresh while keeping valid-ISIN expansion", () => {
    const alpha: LookThroughResponse["underlying_stocks"][number] = {
      isin: null,
      name: "Company Alpha",
      sector: "Financial Services",
      market_cap: "Small Cap",
      direct_value: "0.00",
      fund_value: "1200.00",
      total_value: "1200.00",
      direct_pct: "0.0",
      fund_pct: "100.0",
      total_pct: "100.0",
      via_names: ["Alpha Fund"],
      no_isin: true,
      note: "No ISIN on disclosure",
      sources: [
        {
          source_kind: "fund",
          instrument_id: 21,
          name: "Alpha Fund",
          value: "1200.00",
          pct_of_company: "100.0",
        },
      ],
    };
    const beta: LookThroughResponse["underlying_stocks"][number] = {
      isin: null,
      name: "Company Beta",
      sector: "Healthcare",
      market_cap: "Small Cap",
      direct_value: "0.00",
      fund_value: "900.00",
      total_value: "900.00",
      direct_pct: "0.0",
      fund_pct: "100.0",
      total_pct: "100.0",
      via_names: ["Beta Fund"],
      no_isin: true,
      note: "No ISIN on disclosure",
      sources: [
        {
          source_kind: "fund",
          instrument_id: 22,
          name: "Beta Fund",
          value: "900.00",
          pct_of_company: "100.0",
        },
      ],
    };

    const { rerender } = render(
      <OverlapRiskPage
        data={lookThrough({ underlying_stocks: [alpha, beta, ...sampleStocks] })}
        privacy={false}
        themeKey="light"
      />
    );

    const cardDetails = (name: string) => {
      const cards = screen.getByTestId("underlying-companies-cards");
      const article = Array.from(cards.querySelectorAll("article")).find((el) =>
        el.textContent?.includes(name)
      );
      const details = article?.querySelector("details") ?? null;
      expect(details).not.toBeNull();
      return details as HTMLDetailsElement;
    };

    fireEvent.click(screen.getByRole("button", { name: "Company Alpha" }));
    expect(screen.getByRole("button", { name: "Company Alpha" }).getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByTestId("company-source-breakdown").textContent).toContain("Alpha Fund");
    const alphaDetails = cardDetails("Company Alpha");
    alphaDetails.open = true;
    expect(alphaDetails.open).toBe(true);

    rerender(
      <OverlapRiskPage
        data={lookThrough({ underlying_stocks: [beta, alpha, ...sampleStocks] })}
        privacy={false}
        themeKey="light"
      />
    );
    expect(screen.queryByTestId("company-source-breakdown")).toBeNull();
    expect(screen.getByRole("button", { name: "Company Beta" }).getAttribute("aria-expanded")).toBe("false");
    expect(screen.getByRole("button", { name: "Company Alpha" }).getAttribute("aria-expanded")).toBe("false");
    expect(cardDetails("Company Beta").open).toBe(false);
    expect(cardDetails("Company Alpha").open).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Company Beta" }));
    expect(screen.getByRole("button", { name: "Company Beta" }).getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByTestId("company-source-breakdown").textContent).toContain("Beta Fund");

    fireEvent.click(screen.getByRole("button", { name: "HDFC Bank Ltd" }));
    expect(screen.getByRole("button", { name: "HDFC Bank Ltd" }).getAttribute("aria-expanded")).toBe("true");
    const hdfcDetails = cardDetails("HDFC Bank Ltd");
    hdfcDetails.open = true;
    expect(hdfcDetails.open).toBe(true);

    rerender(
      <OverlapRiskPage
        data={lookThrough({ underlying_stocks: [...sampleStocks, beta, alpha] })}
        privacy={false}
        themeKey="light"
      />
    );
    expect(screen.getByRole("button", { name: "HDFC Bank Ltd" }).getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByTestId("company-source-breakdown").textContent).toContain("Alpha Flexi Cap");
    expect(cardDetails("HDFC Bank Ltd").open).toBe(true);
  });

  it("renders wrapped per-source names and amounts in phone cards and masks them in privacy mode", () => {
    const schemeA = "HDFC NIFTY 50 Index Fund - Direct Plan - Growth";
    const schemeB = "HDFC NIFTY 50 Equal Weight Index Fund - Direct Plan - Growth";
    const sharedPrefixStocks: LookThroughResponse["underlying_stocks"] = [
      {
        ...sampleStocks[0],
        via_names: [schemeA, schemeB],
        sources: [
          {
            source_kind: "fund",
            instrument_id: 10,
            name: schemeA,
            value: "1500.00",
            pct_of_company: "42.9",
          },
          {
            source_kind: "fund",
            instrument_id: 11,
            name: schemeB,
            value: "1000.00",
            pct_of_company: "28.6",
          },
          {
            source_kind: "direct",
            instrument_id: 1,
            name: "HDFC Bank Ltd",
            value: "1000.00",
            pct_of_company: "28.6",
          },
        ],
      },
    ];
    const { rerender } = render(
      <OverlapRiskPage
        data={lookThrough({ underlying_stocks: sharedPrefixStocks })}
        privacy={false}
        themeKey="light"
      />
    );

    const cards = screen.getByTestId("underlying-companies-cards");
    expect(cards.textContent).toContain(schemeA);
    expect(cards.textContent).toContain(schemeB);
    expect(cards.textContent).toContain("Direct holding");
    expect(cards.textContent).toContain("₹1,500.00");
    expect(cards.textContent).toContain("₹1,000.00");

    for (const label of [schemeA, schemeB]) {
      const el = screen.getByText(label, { selector: "li span" });
      expect(el.className).toContain("break-words");
      expect(el.className).not.toContain("truncate");
    }

    rerender(
      <OverlapRiskPage
        data={lookThrough({ underlying_stocks: sharedPrefixStocks })}
        privacy={true}
        themeKey="light"
      />
    );
    expect(screen.getByTestId("underlying-companies-cards").textContent).not.toMatch(/₹\d/);
  });
});
