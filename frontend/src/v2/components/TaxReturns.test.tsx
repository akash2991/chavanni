import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { pickOption } from "../../test/select";
import { TaxReturns } from "./TaxReturns";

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
  total_income: "872500.00",
  tax: "83200.00",
  refund: "6000.00",
  payable: null,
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
      years: [{ ...ROW, id: 9, status: "not_known", regime: null, regime_note: "The computation doesn't say.", filed_on: null, refund: null, payable: "1200.00" }],
    },
  ],
};
const DETAIL: Detail = {
  owner_label: "Asha",
  row: ROW,
  disagreements: [],
  notes: [],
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

function answer(list: object = LIST) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) =>
      Promise.resolve(new Response(JSON.stringify(String(url).endsWith("/4") ? DETAIL : list)))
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
    expect([year, regime, income, refund]).toEqual(["FY 2024-25", "Old", "₹8,72,500", "₹6,000"]);
    expect(filed).toContain("ITR-2");
    const huf = await screen.findByRole("table", { name: "Tax returns of Ravi HUF" });
    expect(cells(huf, /2024-25/)[2]).toBe("—The computation doesn't say.");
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
    render(<TaxReturns panId="" privacy={false} />);
    const table = await screen.findByRole("table", { name: "Tax returns of Asha" });
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    await pickOption(screen.getByRole("combobox", { name: "Financial Year" }), "FY 2023-24 (Apr–Mar)");
    expect(within(screen.getByRole("table", { name: "Tax returns of Asha" })).getAllByRole("row")).toHaveLength(2);
    expect(screen.queryByText("Ravi HUF")).toBeNull();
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
    fireEvent.click(screen.getByRole("button", { name: "All years" }));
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
