import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../../api/schema";
import { pickOption } from "../../../test/select";
import { forgetAnswers } from "../../lib/answers";
import { TaxPage } from "./TaxPage";

type GainsResponse = components["schemas"]["GainsResponse"];

const FY = [2024, 25].join("-");
const exact = { state: "exact", label: "Exact", reasons: [] };

function gainsWithExemptionOrder(shown: boolean): GainsResponse {
  return {
    fy: FY,
    pan: "ABCDE1234F",
    rows: [],
    incomplete_rows: [],
    excluded_sales_count: 0,
    totals_complete: true,
    guessed_class_count: 0,
    speculative_rows: [],
    speculative_rows_count: 0,
    speculative_gain: "0.00",
    rows_filter: "all",
    stcg_111a_gain: "0.00",
    stcg_slab_gain: "0.00",
    ltcg_112a_gain: "300000.00",
    ltcg_112_gain: "0.00",
    exempt_gain: "0.00",
    ltcg_112a_exemption_limit: "125000.00",
    ltcg_112a_exemption_used: "125000.00",
    ltcg_112a_taxable: "175000.00",
    ltcg_112a_headroom: "0.00",
    estimated_stcg_111a_tax: "0.00",
    estimated_ltcg_112a_tax: "21250.00",
    estimated_ltcg_112_tax: "0.00",
    estimate_leaves_out: [],
    loss_set_off_rule_status: "not_verified",
    loss_set_off_rule_ref: "docs/tax-rules.md#loss-set-off",
    loss_set_off_note: "Not verified: loss order.",
    exemption_order_rule_ids: shown ? ["ltcg_112a_exemption_order_fy2024_25"] : [],
    exemption_order_rules: [],
    exemption_order_rule_evidence: shown ? "unverified" : null,
    exemption_order_note: shown
      ? "Not verified: the law does not say whether the exemption is set against the 10% or 12.5% gains first."
      : null,
    gains_quality: exact,
    tax_quality: exact,
    unknown_figures: [],
    section_totals: [],
    rules_disclaimer: "Estimate, not tax advice.",
  } as unknown as GainsResponse;
}

function renderPage(
  shown: boolean,
  pack?: { complete: boolean; count: number },
  changed: Partial<GainsResponse> = {},
  privacy = false,
  onSaveResidency = vi.fn().mockResolvedValue(undefined),
  pan = "ABCDE1234F",
  onSelectFy = vi.fn()
) {
  const gains = { ...gainsWithExemptionOrder(shown), ...changed };
  if (pack) {
    gains.tax_pack_complete = pack.complete;
    gains.tax_pack_missing_count = pack.count;
  }
  return render(
    <TaxPage
      pans={[
        { pan_id: "p1", pan, label: "Asha Example", is_primary: true },
      ]}
      selectedPan="p1"
      onSelectPan={vi.fn()}
      availableFys={[FY]}
      selectedFy={FY}
      onSelectFy={onSelectFy}
      gains={gains}
      harvest={null}
      income={null}
      taxLabels={null}
      privacy={privacy}
      themeKey="light"
      onEditEvent={vi.fn().mockResolvedValue(undefined)}
      onOpenTaxClass={vi.fn()}
      onSaveResidency={onSaveResidency}
      onPricesSaved={vi.fn().mockResolvedValue(undefined)}
    />
  );
}

describe("TaxPage split-year exemption-order note", () => {
  it("shows the Not verified label beside both the exemption and estimated tax when it applies", () => {
    renderPage(true);
    const exemption = screen.getByTestId("exemption-order-exemption");
    expect(exemption.textContent).toContain("Exemption set against 10% gains first");
    expect(exemption.textContent).toContain("Not verified");

    const estimated = screen.getByTestId("exemption-order-estimated-tax");
    expect(estimated.textContent).toContain(
      "Estimated tax uses the exemption on 10% gains first"
    );
    expect(estimated.textContent).toContain("Not verified");
  });

  it("shows neither note when the exemption order does not change the tax", () => {
    renderPage(false);
    expect(screen.queryByTestId("exemption-order-exemption")).toBeNull();
    expect(screen.queryByTestId("exemption-order-estimated-tax")).toBeNull();
  });

  it("renders the rules disclaimer from the API response", () => {
    renderPage(false, undefined, {
      rules_disclaimer: "Estimate, not tax advice. Checked on 2099-01-01.",
    });
    expect(screen.getByText("Estimate, not tax advice. Checked on 2099-01-01.")).toBeTruthy();
  });
});

describe("TaxPage exemption left", () => {
  it("stays a figure when only the tax-free room is unknown", () => {
    renderPage(false, undefined, {
      ltcg_112a_exemption_left: "31700.00",
      ltcg_112a_headroom: "31700.00",
      totals_complete: false,
      unknown_figures: ["ltcg_112a_headroom"],
    });
    expect(screen.getByText(/Exemption left:/).textContent).toContain("31,700");
    expect(screen.getByText(/Tax-free room left:/).textContent).toContain("—");
  });
});

describe("TaxPage banner", () => {
  it("tells sales that are left out from sales that are counted unverified", () => {
    const doubtful: Partial<GainsResponse> = {
      tax_quality: {
        state: "incomplete",
        label: "Incomplete",
        note: null,
        link_path: null,
        reasons: [],
        groups: [
          { left_out: true, count: 1, value: "107200.00", labels: ["Cost unknown", "Purchase date unknown"] },
          { left_out: false, count: 4, value: "654285.00", labels: ["Tax reading not verified"] },
        ],
      },
    };
    const { unmount } = renderPage(false, undefined, doubtful);
    expect(screen.getByText(/left out/).textContent).toMatch(/^1 sale · ₹1.07 L .*cost.*date/);
    expect(screen.getByText(/counted/).textContent).toMatch(/^4 sales · ₹6.54 L .*tax reading/);
    unmount();
    renderPage(false, undefined, doubtful, true);
    expect(screen.getByText(/counted/).textContent).toMatch(/^4 sales · ₹•••• /);
  });
});

describe("TaxPage foreign shares and dividends", () => {
  const foreign_tax = { residency: "unknown", disclaimer: "Best effort, not verified." };

  it("asks nothing when the year has no foreign shares or dividends", () => {
    renderPage(false);
    expect(screen.queryByRole("region", { name: "Foreign shares and dividends" })).toBeNull();
  });

  it("names foreign shares on the slab tile only when its figure counts them", () => {
    const tile = "Debt / specified funds (Slab)";
    const { unmount } = renderPage(false);
    expect(screen.getByText(tile)).toBeTruthy();
    unmount();
    renderPage(false, undefined, { slab_includes_foreign: true });
    expect(screen.getByText(`${tile} and short-term foreign shares`)).toBeTruthy();
  });

  it("saves the residency answer and keeps a refused answer's reason on screen", async () => {
    const save = vi.fn().mockRejectedValueOnce(new Error("Could not reach Chavanni."));
    save.mockResolvedValue(undefined);
    renderPage(false, undefined, { foreign_tax }, false, save);
    expect(screen.getByText("Best effort, not verified.")).toBeTruthy();
    const yes = screen.getByRole("button", { name: "Yes" });
    expect(yes.getAttribute("aria-pressed")).toBe("false");
    await userEvent.click(yes);
    expect(await screen.findByText("Could not reach Chavanni.")).toBeTruthy();
    await userEvent.click(yes);
    expect(save).toHaveBeenLastCalledWith("p1", FY, true);
    await waitFor(() => expect(screen.queryByText("Could not reach Chavanni.")).toBeNull());
  });

  it("shows an unknown other-method total as unknown, with how many sales are missing", () => {
    renderPage(false, undefined, {
      foreign_tax: { ...foreign_tax, residency: "yes" },
      other_method: { short_gain: "0.00", long_gain: null, employee_sales: 0, missing_sales: 1, note: "Not known: 1 sale has no figure by this method." },
    });
    const totals = screen.getByTestId("other-method-totals");
    expect(totals.textContent).toMatch(/Long term: —/);
    expect(totals.textContent).toContain("Not known: 1 sale has no figure by this method.");
  });
});

describe("TaxPage foreign assets tab", () => {
  it("is there only for a person and year with something foreign", () => {
    const { unmount } = renderPage(false);
    expect(screen.queryByRole("tab", { name: "Foreign assets" })).toBeNull();
    unmount();
    renderPage(false, undefined, { foreign_worksheets: true });
    expect(screen.getByRole("tab", { name: "Foreign assets" })).toBeTruthy();
  });
});

describe("TaxPage sales needing details", () => {
  const quality = { state: "incomplete", label: "Incomplete", reasons: [], groups: [] };
  const left_out = {
    sell_event_id: 1,
    lot_id: 2,
    instrument_id: 3,
    instrument_name: "Example Inc",
    account_label: "Broker",
    kind: "equity",
    units: "10.0000",
    sell_date: "2025-03-03",
    actual_cost: "123645.00",
    sale_consideration: "198440.00",
    gain: "74795.00",
    status: "work_this_out_by_hand",
    rules: [],
    assumptions: [],
    quality,
  };
  const withRow = (extra: object) =>
    renderPage(false, undefined, {
      incomplete_rows: [{ ...left_out, ...extra }],
    } as unknown as Partial<GainsResponse>);

  it("shows the API's note on rupee figures that aren't tax figures", () => {
    withRow({ figures_note: "They aren't tax figures." });
    expect(screen.getByText("They aren't tax figures.")).toBeTruthy();
  });

  it("adds no note when the API sends none", () => {
    withRow({});
    expect(screen.getByText("Example Inc")).toBeTruthy();
    expect(screen.queryByText(/tax figures/)).toBeNull();
  });
});

describe("a HUF's tax", () => {
  it("warns that the figures follow the rules for individuals", () => {
    renderPage(false).unmount();
    expect(screen.queryByText("HUF tax isn't supported")).toBeNull();
    // The 4th letter of a HUF's PAN is H.
    renderPage(false, undefined, {}, false, undefined, "ABCDE1234F".replace("D", "H"));
    expect(screen.getByText("HUF tax isn't supported")).toBeTruthy();
  });
});

describe("TaxPage financial year", () => {
  const choices = async () => {
    fireEvent.click(screen.getByRole("combobox", { name: "Financial Year" }));
    const names = (await screen.findAllByRole("option")).map((o) => o.textContent);
    fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
    return names;
  };

  it("is one choice for all tabs, with every year and years without trades only for tax returns", async () => {
    const row = {
      id: 1, financial_year: "2019-20", assessment_year: "2020-21", status: "assumed", filed_on: null, revised: false,
      form: null, regime: "old", regime_note: null, total_income: "500000.00", total_income_note: null, taxable_income: "500000.00", tax: "0.00",
      at_filing: { outcome: "nothing", amount: "0.00", reason: null }, held: [], missing: [], lower_lines: 0, not_adding_up: 0,
    };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(
      url.includes("family-rent") ? { years: [], people: [], rules: [] } : { owners: [{ pan_id: "p1", label: "Asha", years: [row] }] }
    ))));
    const onSelectFy = vi.fn();
    renderPage(false, undefined, {}, false, undefined, "ABCDE1234F", onSelectFy);
    expect(await choices()).toEqual([`FY ${FY}`]);
    fireEvent.click(screen.getByRole("tab", { name: "Tax returns" }));
    await screen.findByRole("table", { name: "Tax returns of Asha" });
    expect(screen.getByRole("combobox", { name: "Financial Year" }).textContent).toContain("All years");
    expect(await choices()).toEqual(["All years", ...[`FY ${FY}`, "FY 2019-20"].sort().reverse()]);
    const pick = async (name: string) => pickOption(screen.getByRole("combobox", { name: "Financial Year" }), name);
    // A year only the returns have stays here.
    await pick("FY 2019-20");
    expect(onSelectFy).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("tab", { name: /Realized gains/ }));
    expect(screen.getByRole("combobox", { name: "Financial Year" }).textContent).toContain(FY);
    fireEvent.click(screen.getByRole("tab", { name: "Tax returns" }));
    await screen.findByRole("table", { name: "Tax returns for FY 2019-20" });
    expect(screen.getByRole("combobox", { name: "Financial Year" }).textContent).toContain("2019-20");
    await pick(`FY ${FY}`);
    expect(onSelectFy).toHaveBeenCalledWith(FY);
    expect(screen.getByText(`No tax papers here for FY ${FY}.`)).toBeTruthy();
    vi.unstubAllGlobals();
  });
});

describe("TaxPage and the plan", () => {
  it("shows what the plan says to do about tax above the tabs, the earliest first, with the days left", async () => {
    const text = "## Recommendations\n| Do | Who | By | Page |\n| --- | --- | --- | --- |\n" +
      "| Pay advance tax of ₹5,00,000 | Asha | 2027-03-15 | tax |\n| Ask the CA about GST | Asha | 2027-01-10 | Tax |\n" +
      "| Send Form 16 | Ravi | 2026-12-30 | tax |\n| Collect the tickets | Ravi | 2027-01-31 | tax |\n" +
      "| Sell the coins | Ravi | 2027-01-05 | metals |\n\n## Tax planning\nPage: tax\n" +
      "### What is advance tax?\nStatus: Answered\n**Tax paid in four parts through the year.**\n\nThe dates.\n";
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ text, today: "2027-01-01", rows: [] }), { status: 200 })));
    // Earlier tests answered every address with their own page's data.
    forgetAnswers();
    renderPage(false, undefined, {}, true);
    const part = await screen.findByRole("region", { name: "To do and answers" });
    const steps = () => Array.from(part.querySelectorAll("ul[aria-label='To do'] > li"), (li) => li.textContent);
    // One row until it is opened, with the step that is due first.
    expect(steps()).toEqual([]);
    expect(part.textContent).toContain("Overdue by 2 daysSend Form 16");
    expect(part.compareDocumentPosition(screen.getByRole("tablist", { name: "Tax views" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "4 to do" }));
    expect(steps().slice(0, 3)).toEqual([
      "Overdue by 2 daysBy 30 Dec 2026Send Form 16Who: Ravi",
      "9 days leftBy 10 JanAsk the CA about GSTWho: Asha",
      "30 days leftBy 31 JanCollect the ticketsWho: Ravi",
    ]);
    // Privacy mode hides the amount, as on the planning page.
    expect(steps()[3]).toBe("73 days leftBy 15 MarPay advance tax of ₹••••Who: Asha");
    expect(screen.queryByText("Tax paid in four parts through the year.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Questions and answers (1)" }));
    expect(screen.getByText("Tax paid in four parts through the year.")).toBeTruthy();
    expect(screen.getByText("Answered").textContent).toBe("Status: Answered");
    expect(screen.getByRole("link", { name: "All to do →" }).getAttribute("href")).toBe("#todo");
    forgetAnswers();
    vi.unstubAllGlobals();
  });
});
