import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import type { LedgerChartProps } from "../../charts/LedgerChart";
import { readChartTokens } from "../../charts/theme";
import { GroupReturns, TaxReturns as Returns, useTaxReturns } from "./TaxReturns";

let chart: LedgerChartProps | null = null;
vi.mock("../../charts/LedgerChart", () => ({
  LedgerChart: (props: LedgerChartProps) => {
    chart = props;
    return <section aria-label={props.title}>{props.headerExtra}</section>;
  },
}));

const TaxReturns = ({ panId, year = "", privacy }: { panId: string; year?: string; privacy: boolean }) => {
  const returns = useTaxReturns(panId, true);
  return (
    <>
      <GroupReturns returns={returns} year={year} />
      <Returns returns={returns} panId={panId} year={year} privacy={privacy} />
    </>
  );
};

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
  total_income: "1031500.00",
  total_income_note: null,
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
  income_steps: [
    { code: "total", label: "Total income", amount: "1081500.00" },
    { code: "less", label: "Exempt salary, such as HRA", amount: "50000.00" },
    { code: "gross", label: "Gross Total Income", amount: "1031500.00" },
    { code: "less", label: "80C", amount: "159003.00" },
    { code: "rounding", label: "Rounding", amount: "3.00" },
    { code: "taxable", label: "Taxable income", amount: "872500.00" },
  ],
  no_income_steps: null,
  business_receipts: "4400.00",
  other_exempt_income: "1700.00",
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
  chart = null;
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("TaxReturns", () => {
  it("lists each person's years, with what is missing and what is lower in the return", async () => {
    answer();
    render(<TaxReturns panId="" privacy={false} />);
    const table = await screen.findByRole("table", { name: "Tax returns of Asha" });
    const [year, filed, regime, total, income, , refund, papers] = cells(table, /2024-25/);
    expect([year, regime, total, income, refund]).toEqual(["FY 2024-25", "Old", "₹10,31,500", "₹8,72,500", "₹6,000 refund"]);
    expect(filed).toContain("ITR-2");
    const huf = await screen.findByRole("table", { name: "Tax returns of Ravi HUF" });
    expect(cells(huf, /2024-25/)[2]).toBe("—The computation doesn't say.");
    expect(cells(huf, /2024-25/)[6]).toBe("₹1,200 to pay");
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
    expect(within(screen.getByRole("table", { name: "Tax returns for FY 2023-24" })).getAllByRole("row")).toHaveLength(2);
    expect(chart).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Year on year" })).toBeNull();
    expect(screen.queryByText("Ravi HUF")).toBeNull();
    // Choosing another year closes the one that is open.
    fireEvent.click(screen.getAllByRole("button", { name: "Open FY 2023-24 of Asha" })[0]);
    expect(screen.queryByRole("table", { name: /^Tax returns/ })).toBeNull();
    rerender(<TaxReturns panId="" year="2030-31" privacy={false} />);
    expect(screen.getByText("No tax papers here for FY 2030-31.")).toBeTruthy();
  });

  it.each([
    [{ outcome: "refund", amount: "6000.00", reason: null }, "₹6,000 refund", "text-gain"],
    [{ outcome: "paid", amount: "4500.00", reason: null }, "₹4,500 extra tax paid", "text-loss"],
    [{ outcome: "to_pay", amount: "1200.00", reason: null }, "₹1,200 to pay", "text-loss"],
    [{ outcome: "nothing", amount: "0.00", reason: null }, "Nothing due", null],
    [{ outcome: "not_known", amount: null, reason: "Needs the tax computation." }, "— Needs the tax computation.", null],
  ] as const)("says what was settled at filing, a refund in green and tax paid in red (%o)", async (at_filing, text, look) => {
    answer({ owners: [{ ...LIST.owners[0], years: [{ ...ROW, at_filing }] }] });
    render(<TaxReturns panId="" privacy={false} />);
    const table = await screen.findByRole("table", { name: "Tax returns of Asha" });
    expect(cells(table, /2024-25/)[6]).toBe(text);
    const cell = within(table).getAllByRole("cell")[6];
    expect(cell.querySelector(".text-gain, .text-loss")?.className.match(/text-(gain|loss)/)?.[0] ?? null).toBe(look);
    // An arrow says it without the colour.
    expect(cell.querySelectorAll("svg")).toHaveLength(look ? 1 : 0);
  });

  it("says why the total income isn't known, and doesn't repeat that the computation differs", async () => {
    const years = [
      { ...ROW, total_income: null, total_income_note: "Needs the tax computation." },
      { ...ROW, id: 5, financial_year: "2023-24", status: "differs", regime_note: "From a computation that isn't quite what was filed." },
    ];
    answer({ owners: [{ ...LIST.owners[0], years }] });
    render(<TaxReturns panId="" privacy={false} />);
    const table = await screen.findByRole("table", { name: "Tax returns of Asha" });
    expect(cells(table, /2024-25/)[3]).toBe("— Needs the tax computation.");
    expect(cells(table, /2023-24/).slice(1, 3)).toEqual(["Filed, computation differs20 Jul 2025 · ITR-2", "Old"]);
  });

  const TWO_YEARS = {
    owners: [
      { ...LIST.owners[0], years: [ROW, { ...ROW, id: 5, financial_year: "2022-23", taxable_income: "500500.00" }] },
      LIST.owners[1],
    ],
  };

  it("groups by person or by year, and remembers it", async () => {
    answer(TWO_YEARS);
    const { unmount } = render(<TaxReturns panId="" privacy={false} />);
    fireEvent.click(within(await screen.findByLabelText("Group by")).getByText("Year"));
    const tables = screen.getAllByRole("table").map((t) => t.getAttribute("aria-label"));
    expect(tables).toEqual(["Tax returns for FY 2024-25", "Tax returns for FY 2022-23"]);
    const latest = screen.getByRole("table", { name: "Tax returns for FY 2024-25" });
    expect(within(latest).getAllByRole("columnheader")[0].textContent).toBe("Person");
    expect(cells(latest, /^Asha/)[0]).toBe("Asha");
    expect(cells(latest, /^Ravi HUF/)[0]).toBe("Ravi HUFPAN not in Chavanni");
    unmount();
    const again = render(<TaxReturns panId="" privacy={false} />);
    expect(await screen.findByRole("table", { name: "Tax returns for FY 2024-25" })).toBeTruthy();
    // One person is one table, whatever was chosen for the family.
    again.rerender(<TaxReturns panId="asha" privacy={false} />);
    expect(screen.getByRole("table", { name: "Tax returns of Asha" })).toBeTruthy();
    expect(screen.queryByLabelText("Group by")).toBeNull();
  });

  it("draws one person's figures side by side, or the family's stacked, with a gap where one isn't known", async () => {
    answer(TWO_YEARS);
    const { rerender } = render(<TaxReturns panId="" privacy={false} />);
    await screen.findByRole("region", { name: "Year on year" });
    fireEvent.click(within(screen.getByLabelText("Show")).getByText("Taxable income"));
    expect(chart?.tableHeaders).toEqual(["Financial year", "Asha (₹)", "Ravi HUF (₹)"]);
    expect(chart?.tableRows).toEqual([["FY 2022-23", "5,00,500", "—"], ["FY 2023-24", "—", "—"], ["FY 2024-25", "8,72,500", "8,72,500"]]);
    const drawn = () => chart!.buildOption(readChartTokens()).series as { stack?: string; data: unknown[] }[];
    expect(drawn().map((s) => [s.stack, s.data])).toEqual([["people", [500500, "-", 872500]], ["people", ["-", "-", 872500]]]);
    rerender(<TaxReturns panId="asha" privacy={false} />);
    expect(chart?.tableHeaders).toEqual(["Financial year", "Total income (₹)", "Taxable income (₹)", "Tax (₹)"]);
    expect(drawn().every((s) => s.stack === undefined)).toBe(true);
    expect(screen.queryByLabelText("Show")).toBeNull();
    rerender(<TaxReturns panId="asha" privacy />);
    expect(JSON.stringify(chart?.tableRows)).not.toMatch(/8,72,500/);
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
    expect(screen.getByRole("region", { name: "At filing" }).querySelectorAll(".text-loss")).toHaveLength(1);
    expect(text).toContain("Tax with interest and fee₹83,200Less: tax deducted (TDS and TCS)₹89,200");
    expect(text).toContain("Seen in the bank, 19 Jul 2025.");
    expect(text).toContain("The computation has ₹4,700 as paid at filing.");
  });

  it("draws every step from what was earned to the tax", async () => {
    answer();
    const { container } = render(<TaxReturns panId="" privacy={false} />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Open FY 2024-25 of Asha" }))[0]);
    await screen.findByRole("region", { name: "From income to tax" });
    expect(chart?.tableRows).toEqual([
      ["Total income", "10,81,500"], ["Less: Exempt salary, such as HRA", "50,000"], ["Gross Total Income", "10,31,500"],
      ["Less: 80C", "1,59,003"], ["Rounding", "3"], ["Taxable income", "8,72,500"], ["Tax", "83,200"],
    ]);
    const [offset, bars] = chart!.buildOption(readChartTokens()).series as unknown as [
      { data: number[] }, { data: { value: number }[]; label: { formatter: (p: { dataIndex: number }) => string } },
    ];
    // Each part hangs from where the one before it ended. Rounding is too small to draw.
    expect(offset.data).toEqual([0, 1031500, 0, 872497, 0, 0]);
    expect(bars.data.map((b) => b.value)).toEqual([1081500, 50000, 1031500, 159003, 872500, 83200]);
    expect([0, 1].map((dataIndex) => bars.label.formatter({ dataIndex }))).toEqual(["₹10,81,500", "−₹50,000"]);
    expect(container.textContent).toContain("Business receipts: ₹4,400. Only the income from them counts.");
    expect(container.textContent).toContain("Other exempt income, not included: ₹1,700");
  });

  it("shows no steps where they don't add up, and says why", async () => {
    answer(LIST, { ...DETAIL, income_steps: [], no_income_steps: "A made-up reason for no steps." });
    render(<TaxReturns panId="" privacy={false} />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Open FY 2024-25 of Asha" }))[0]);
    const text = (await screen.findByRole("region", { name: "From income to tax" })).textContent;
    expect(text).toContain("Total income₹10,31,500Taxable income₹8,72,500Tax₹83,200");
    expect(text).toContain("A made-up reason for no steps.");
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
    expect(container.textContent).not.toMatch(/10,31,500|8,72,500|83,200|6,000|1,200/);
    fireEvent.click(open);
    await screen.findByRole("table", { name: "Side by side" });
    expect(JSON.stringify(chart?.tableRows)).not.toMatch(/10,81,500|50,000/);
    expect(container.textContent).not.toMatch(/2,500|2,000|2,480|1,700|4,400|1,59,000|₹10|₹20|1000000002/);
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
