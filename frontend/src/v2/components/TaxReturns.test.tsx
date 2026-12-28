import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { TaxReturns as Returns, useTaxReturns } from "./TaxReturns";

const TaxReturns = ({ panId, year = "", privacy }: { panId: string; year?: string; privacy: boolean }) => (
  <Returns returns={useTaxReturns(panId, true)} panId={panId} year={year} privacy={privacy} />
);

type Row = components["schemas"]["TaxReturnRowDto"];
type Detail = components["schemas"]["TaxReturnDetailResponse"];

const ROW: Row = {
  id: 4,
  financial_year: "2024-25",
  assessment_year: "2025-26",
  status: "matched",
  filed_on: "2025-07-20",
  revised: false,
  form: "ITR-2",
  regime: "old",
  regime_note: null,
  taxable_income: "872500.00",
  tax: "83200.00",
  at_filing: { outcome: "refund", amount: "6000.00", reason: null },
  held: ["Tax computation", "ITR acknowledgment", "TIS"],
  missing: ["AIS", "Form 26AS"],
  lower_lines: 1,
  not_adding_up: 0,
};
const LIST = {
  owners: [
    { pan_id: "asha", label: "Asha", years: [ROW] },
    {
      pan_id: null,
      label: "Ravi HUF",
      years: [{ ...ROW, id: 9, status: "not_known", regime: null, regime_note: "The computation doesn't say.", filed_on: null, at_filing: { outcome: "to_pay", amount: "1200.00", reason: null } }],
    },
  ],
};
const DETAIL: Detail = {
  owner_label: "Asha",
  row: ROW,
  disagreements: [],
  notes: [],
  filing_steps: [
    { code: "filing", label: "Tax with interest and fee", amount: "83200.00" },
    { code: "filing", label: "Less: tax deducted (TDS and TCS)", amount: "89200.00" },
    { code: "filing", label: "Refund", amount: "6000.00" },
  ],
  computation_paid: null,
  paid_in_bank_on: null,
  lines: [
    {
      code: "dividend",
      label: "Dividends",
      official: { state: "listed", amount: "2500.00" },
      filed: { state: "listed", amount: "500.00" },
      ledger: "2480.00",
      bank: "2100.00",
      difference: "-2000.00",
      filed_lower: true,
      notes: ["A made-up reason."],
    },
    {
      code: "rent",
      label: "Rent received",
      official: { state: "no_paper", amount: null },
      filed: { state: "not_listed", amount: null },
      ledger: null,
      bank: null,
      difference: null,
      filed_lower: false,
      notes: [],
    },
  ],
  return_lines: [{ code: "deductions", label: "Deductions", amount: "159000.00" }],
  documents: [
    {
      file_id: "tax-4",
      kind: "itr_v",
      kind_label: "ITR acknowledgment",
      file_name: "sample.pdf",
      printed_on: "2025-07-20",
      filed_on: "2025-07-20",
      ack_number: "100000000200725",
      revised: false,
      shown: true,
      problems: [{ line: "Taxes paid", page: 1, adds_to: "10.00", printed: "20.00" }],
    },
  ],
};

function answer(list: object = LIST, detail: object = DETAIL) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) =>
      Promise.resolve(new Response(JSON.stringify(String(url).endsWith("/4") ? detail : list)))
    )
  );
}
const cells = (table: HTMLElement, name: RegExp) =>
  within(within(table).getByRole("row", { name })).getAllByRole("cell").map((c) => c.textContent);

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("TaxReturns", () => {
  it("lists each person's years, with what is missing and what is lower in the return", async () => {
    answer();
    render(<TaxReturns panId="" privacy={false} />);
    const table = await screen.findByRole("table", { name: "Tax returns of Asha" });
    const [year, filed, regime, income, , refund, papers] = cells(table, /2024-25/);
    expect([year, regime, income, refund]).toEqual(["FY 2024-25", "Old", "₹8,72,500", "₹6,000 refund"]);
    expect(filed).toContain("ITR-2");
    const huf = await screen.findByRole("table", { name: "Tax returns of Ravi HUF" });
    expect(cells(huf, /2024-25/)[2]).toBe("—The computation doesn't say.");
    expect(cells(huf, /2024-25/)[5]).toBe("₹1,200 to pay");
    expect(papers).toContain("Missing: AIS, Form 26AS");
    expect(papers).toContain("1 income line is lower in the return");
    expect(screen.getByText("PAN not in Chavanni")).toBeTruthy();
    expect(within(huf).getByText("Not known if filed")).toBeTruthy();
    expect(screen.queryByText(/Acknowledgment missing/)).toBeNull();
    const phone = screen.getByRole("list", { name: "Tax returns of Ravi HUF, by year" });
    expect(phone.textContent).toContain("Regime: — · The computation doesn't say.");
    expect(screen.getByText(/isn't tax advice/)).toBeTruthy();
  });

  it.each([
    ["assumed", "20 Jul 2025 · ITR-2"],
    ["named", "20 Jul 2025 · ITR-2"],
    ["which_not_known", "Version not known20 Jul 2025 · ITR-2"],
  ] as const)("says once that the acknowledgment is missing (%s)", async (status, filed) => {
    answer({ owners: [{ ...LIST.owners[0], years: [{ ...ROW, status, held: ["Tax computation"], missing: ["ITR acknowledgment"] }] }] });
    render(<TaxReturns panId="" privacy={false} />);
    const table = await screen.findByRole("table", { name: "Tax returns of Asha" });
    expect(cells(table, /2024-25/)[1]).toBe(filed);
    expect(within(table).getAllByText(/acknowledgment/i)).toHaveLength(1);
  });

  it("lists one year when it is chosen, and leaves out people without it", async () => {
    const earlier = { ...ROW, id: 5, financial_year: "2023-24" };
    answer({ owners: [{ ...LIST.owners[0], years: [ROW, earlier] }, LIST.owners[1]] });
    const { rerender } = render(<TaxReturns panId="" privacy={false} />);
    const table = await screen.findByRole("table", { name: "Tax returns of Asha" });
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    rerender(<TaxReturns panId="" year="2023-24" privacy={false} />);
    expect(within(screen.getByRole("table", { name: "Tax returns of Asha" })).getAllByRole("row")).toHaveLength(2);
    expect(screen.queryByText("Ravi HUF")).toBeNull();
    // Choosing another year closes the one that is open.
    fireEvent.click(screen.getAllByRole("button", { name: "Open FY 2023-24 of Asha" })[0]);
    expect(screen.queryByRole("table", { name: "Tax returns of Asha" })).toBeNull();
    rerender(<TaxReturns panId="" year="2030-31" privacy={false} />);
    expect(screen.getByText("No tax papers here for FY 2030-31.")).toBeTruthy();
  });

  it.each([
    [{ outcome: "paid", amount: "4500.00", reason: null }, "₹4,500 extra tax paid"],
    [{ outcome: "nothing", amount: "0.00", reason: null }, "Nothing due"],
    [{ outcome: "not_known", amount: null, reason: "Needs the tax computation." }, "— Needs the tax computation."],
  ] as const)("says what was settled at filing (%o)", async (at_filing, text) => {
    answer({ owners: [{ ...LIST.owners[0], years: [{ ...ROW, at_filing }] }] });
    render(<TaxReturns panId="" privacy={false} />);
    expect(cells(await screen.findByRole("table", { name: "Tax returns of Asha" }), /2024-25/)[5]).toBe(text);
  });

  it("gives every person's table the same columns", async () => {
    answer();
    render(<TaxReturns panId="" privacy={false} />);
    const [a, b] = (await screen.findAllByRole("table")).map((t) => [t.className, ...within(t).getAllByRole("columnheader").map((h) => h.className)]);
    expect(a).toEqual(b);
    expect(a[0]).toContain("table-fixed");
  });

  it("shows the steps to the extra tax, the bank payment and what the computation has instead", async () => {
    const at_filing = { outcome: "paid", amount: "4500.00", reason: null };
    answer(LIST, { ...DETAIL, row: { ...ROW, at_filing }, computation_paid: "4700.00", paid_in_bank_on: "2025-07-19" });
    render(<TaxReturns panId="" privacy={false} />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Open FY 2024-25 of Asha" }))[0]);
    const text = (await screen.findByRole("region", { name: "At filing" })).textContent;
    expect(text).toContain("Tax with interest and fee₹83,200Less: tax deducted (TDS and TCS)₹89,200");
    expect(text).toContain("Seen in the bank, 19 Jul 2025.");
    expect(text).toContain("The computation has ₹4,700 as paid at filing.");
    expect(screen.getByText(/The return calls it “Total income”/)).toBeTruthy();
  });

  it("shows only the chosen person", async () => {
    answer();
    render(<TaxReturns panId="asha" privacy={false} />);
    await screen.findByRole("table", { name: "Tax returns of Asha" });
    expect(screen.queryByText("Ravi HUF")).toBeNull();
  });

  it("opens a year side by side and goes back", async () => {
    answer();
    render(<TaxReturns panId="" privacy={false} />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Open FY 2024-25 of Asha" }))[0]);
    const table = await screen.findByRole("table", { name: "Side by side" });
    expect(cells(table, /^Dividends/)).toEqual([
      "DividendsReturn is lower", "₹2,500", "₹500", "−₹2,000", "₹2,480₹2,100in bank statements",
    ]);
    expect(cells(table, /^Rent/)).toEqual(["Rent received", "—", "Not listed", "", "—"]);
    expect(within(table).getByText("A made-up reason.")).toBeTruthy();
    expect(screen.getByText(/acknowledgment 100000000200725/)).toBeTruthy();
    expect(screen.getByText(/Taxes paid doesn't add up/).textContent).toContain("come to ₹10");
    fireEvent.click(screen.getByRole("button", { name: "Back to all returns" }));
    expect(screen.getByRole("table", { name: "Tax returns of Asha" })).toBeTruthy();
  });

  it("hides every figure and the acknowledgment number in privacy mode", async () => {
    answer();
    const { container } = render(<TaxReturns panId="" privacy />);
    const [open] = await screen.findAllByRole("button", { name: "Open FY 2024-25 of Asha" });
    expect(container.textContent).not.toMatch(/8,72,500|83,200|6,000|1,200/);
    fireEvent.click(open);
    await screen.findByRole("table", { name: "Side by side" });
    expect(container.textContent).not.toMatch(/2,500|2,000|2,480|1,59,000|₹10|₹20|1000000002/);
  });

  it("says how to add documents when there are none, and offers a retry when loading fails", async () => {
    answer({ owners: [] });
    render(<TaxReturns panId="" privacy={false} />);
    expect(await screen.findByText("No tax documents here yet")).toBeTruthy();
    cleanup();
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    render(<TaxReturns panId="" privacy={false} />);
    expect(await screen.findByRole("button", { name: "Try again" })).toBeTruthy();
  });
});
