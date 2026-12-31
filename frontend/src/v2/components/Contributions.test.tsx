import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { useRangedReport } from "../hooks/useRangedReport";
import { NO_DATA, YEAR } from "../testRange";
import { Contributions } from "./Contributions";

const split = (sip: string | null, lump: string | null, total: string | null, more: object = {}) => ({
  sip,
  lump_sum: lump,
  total,
  sip_by_pattern: "0.00",
  sip_count: 1,
  sip_by_pattern_count: 0,
  lump_sum_count: 1,
  unknown_count: 0,
  ...more,
});
const FUNDS = {
  rows: [
    { pan_id: "p1", label: "Asha", split: split("6000.00", "75000.00", "81000.00") },
    { pan_id: "p2", label: "Ravi", split: split(null, null, null, { unknown_count: 2 }) },
  ],
  total: split("6000.00", "75000.00", "81000.00", {
    sip_by_pattern: "4000.00",
    sip_by_pattern_count: 2,
    unknown_count: 2,
  }),
  metal_total: null as string | null,
};
const DEPOSITS = {
  rows: [
    {
      pan_id: "p1",
      label: "Asha",
      inr: split("15000.00", "5000.00", "20000.00"),
      usd: split("165.93", "55.31", "221.24"),
    },
  ],
  total_inr: split("15000.00", "5000.00", "20000.00"),
  total_usd: split("165.93", "55.31", "221.24"),
  gst_inr: "90.00",
  gst_unknown_count: 1,
};
const NO_TOTAL = { split: null, sip_pct: null, lump_sum_pct: null, us_purchases_without_deposits: [] };
const NONE = { range: YEAR, total: NO_TOTAL, mutual_funds: null, us_deposits: null, us_deposits_errors: [] as string[] };

const response = (body: object) => new Response(JSON.stringify({ ...NONE, ...body }));

function answer(body: object) {
  const mock = vi.fn().mockResolvedValueOnce(response(body));
  vi.stubGlobal("fetch", mock);
  return mock;
}

function Loaded({ panId = "", privacy = false }: { panId?: string; privacy?: boolean }) {
  const report = useRangedReport<components["schemas"]["ContributionsResponse"]>(
    "test", `/api/contributions?pan_id=${panId}`, 1
  );
  return <Contributions report={report} privacy={privacy} />;
}
const card = (props: { panId?: string; privacy?: boolean } = {}) => <Loaded {...props} />;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Contributions", () => {
  it("shows funds and US deposits apart, with the estimated part and what is unknown", async () => {
    answer({ mutual_funds: FUNDS, us_deposits: DEPOSITS });
    const { container } = render(card());
    const funds = await screen.findByRole("table", { name: "Fund purchases" });
    const cells = (name: RegExp) =>
      within(within(funds).getByRole("row", { name })).getAllByRole("cell").map((c) => c.textContent);
    expect(cells(/^Asha/)).toEqual(["Asha", "₹6,000", "₹75,000", "₹81,000"]);
    expect(cells(/^Ravi/)).toEqual(["Ravi", "—", "—", "—"]);
    expect(cells(/^Total/)).toEqual(["Total", "₹6,000", "₹75,000", "₹81,000"]);
    expect(container.textContent).toMatch(/₹4,000 of the SIP total is an estimate/);
    expect(container.textContent).toMatch(/2 purchases have no known amount/);
    const deposits = screen.getByRole("table", { name: "US deposits" });
    expect(within(deposits).getByRole("row", { name: /^Asha/ }).textContent).toContain("$165.93");
    expect(container.textContent).toMatch(/₹90 GST \(not known for 1 of them\)/);
    expect(container.textContent).not.toMatch(/₹0 of the SIP total/);
  });

  it("leads with SIP and lump sum over both sources", async () => {
    const total = {
      ...NO_TOTAL, split: split("21000.00", "80000.00", "101000.00"), sip_pct: "20.8", lump_sum_pct: "79.2",
    };
    answer({ total, mutual_funds: FUNDS, us_deposits: DEPOSITS });
    const { container } = render(card());
    await screen.findByRole("table", { name: "Fund purchases" });
    expect(container.querySelector("dl")?.textContent).toBe("SIP₹21,000 20.8%Lump sum₹80,000 79.2%");
  });

  it("hides every amount in privacy mode", async () => {
    answer({ mutual_funds: FUNDS, us_deposits: DEPOSITS });
    const { container } = render(card({ privacy: true }));
    await screen.findByRole("table", { name: "US deposits" });
    expect(container.textContent).not.toMatch(/[₹$]\s?\d/);
  });

  it("shows nothing when there is nothing to show", async () => {
    const mock = answer({ range: NO_DATA });
    const { container } = render(card());
    await waitFor(() => expect(mock).toHaveBeenCalled());
    await waitFor(() => expect(container.textContent).toBe(""));
  });

  it("keeps its range control when nothing went in during that range", async () => {
    answer({});
    render(card());
    expect(await screen.findByText("Nothing was put in during this period.")).toBeTruthy();
    expect(screen.getByText("28 Dec 2025 to 28 Dec 2026")).toBeTruthy();
    expect(screen.getByRole("group", { name: "Date range: SIP and lump sum" })).toBeTruthy();
  });

  it("asks for the chosen person and never shows the last one's figures meanwhile", async () => {
    const mock = answer({ mutual_funds: FUNDS });
    const { rerender, container } = render(card());
    await screen.findByRole("table", { name: "Fund purchases" });
    mock.mockReturnValueOnce(new Promise(() => {}));
    rerender(card({ panId: "p2" }));
    expect(container.textContent).toContain("Loading…");
    expect(container.textContent).not.toMatch(/₹/);
    expect(String(mock.mock.calls[1][0])).toContain("pan_id=p2");
  });

  it("says what is wrong with the saved deposits and keeps the funds", async () => {
    answer({ mutual_funds: FUNDS, us_deposits_errors: ["Deposit 3: date is in the future."] });
    render(card());
    expect((await screen.findByRole("alert")).textContent).toContain("Deposit 3");
    expect(screen.getByRole("table", { name: "Fund purchases" })).toBeTruthy();
  });

  it("shows a load error and recovers", async () => {
    const mock = vi.fn().mockRejectedValueOnce(new TypeError("offline"));
    mock.mockResolvedValueOnce(response({ mutual_funds: FUNDS }));
    vi.stubGlobal("fetch", mock);
    render(card());
    await screen.findByRole("alert");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("table", { name: "Fund purchases" })).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
