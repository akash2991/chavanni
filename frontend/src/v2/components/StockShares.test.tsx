import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CurrencyContext, type CurrencyView } from "../lib/currency";
import type { Holding, Row } from "./holdingFigures";
import StockShares from "./StockShares";

const chart = vi.hoisted(() => ({ setOption: vi.fn(), on: vi.fn(), resize: vi.fn(), dispose: vi.fn() }));
vi.mock("../../charts/echartsLoader", () => ({
  loadECharts: async () => ({ init: () => chart, getInstanceByDom: () => chart }),
}));

const usdRate = { rate: 90, date: "2026-12-24", source: "SBI" };
const stock = (id: number, pct: string | null, over: Partial<Holding> = {}): Row => ({
  holding: {
    instrument_id: id, name: `Sample ${id} Ltd`, ticker: `SMP${id}`, currency: "INR",
    market_value: pct && `${Number(pct) * 10000}`, ...over,
  } as unknown as Holding,
  hasUnits: true, deposit: null, people: [], gaps: {}, sharePct: pct,
});
const media = (matches: boolean) => () => ({ matches, addEventListener: vi.fn(), removeEventListener: vi.fn() });
const onSelect = vi.fn();
const show = async (rows: Row[], { choice = "original" as CurrencyView["choice"], privacy = false } = {}) => {
  const result = render(
    <CurrencyContext.Provider value={{ choice, usdRate }}>
      <StockShares of="India stocks" rows={rows} privacy={privacy} onSelect={onSelect} />
    </CurrencyContext.Provider>
  );
  await act(async () => {});
  return result;
};
/** The figures behind the bars. */
const table = () => {
  fireEvent.click(screen.getAllByRole("button", { name: "Show as table" })[1]);
  return within(screen.getByRole("table")).getAllByRole("row").slice(1).map((r) => within(r).getAllByRole("cell").map((c) => c.textContent));
};
const bars = () => chart.setOption.mock.calls.map(([o]) => o).filter((o) => o.xAxis).at(-1).series[0].data as { value: number }[];

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.stubGlobal("matchMedia", media(false));
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("StockShares", () => {
  it("shows the server's shares, largest first, and says how many have no price", async () => {
    await show([stock(1, "20.00"), stock(2, null), stock(3, "80.00")]);
    expect(bars().map((b) => b.value)).toEqual([80, 20]);
    expect(screen.getByRole("note").textContent).toBe("1 holding without a price is left out.");
    expect(table()).toEqual([["Sample 3", "80.00%", "₹8,00,000"], ["Sample 1", "20.00%", "₹2,00,000"]]);
  });

  it("follows the dollar view, keeps a US stock's own dollars, and hides amounts", async () => {
    const us = [stock(1, "60.00", { currency: "USD", native_market_value: "6500.50" }), stock(2, "40.00")];
    await show(us);
    expect(table().map((r) => r[2])).toEqual(["$6,500.50", "₹4,00,000"]);
    cleanup();
    await show(us, { choice: "USD" });
    expect(table()[1][2]).toBe("$4,444.44");
    cleanup();
    const { container } = await show(us, { privacy: true });
    table();
    expect(container.textContent).not.toMatch(/[₹$]\s?\d/);
  });

  it("puts the smallest into one bar past 25, and lists them all in the table", async () => {
    await show(Array.from({ length: 30 }, (_, i) => stock(i + 1, i < 20 ? "4.50" : "1.00")));
    expect(bars()).toHaveLength(25);
    expect(bars()[24].value).toBeCloseTo(6);
    expect(table()).toHaveLength(30);
  });

  it("opens a stock on a click, and on a touch screen on the second tap", async () => {
    await show([stock(7, "70.00"), stock(8, "30.00")]);
    const press = async () => {
      fireEvent.pointerDown(screen.getAllByRole("img")[0]);
      await act(async () => {});
    };
    await press();
    await press();
    expect(chart.on).toHaveBeenCalledTimes(1);
    const click = chart.on.mock.calls[0][1] as (e: { dataIndex: number }) => void;
    click({ dataIndex: 1 });
    expect(onSelect).toHaveBeenLastCalledWith(8);
    vi.stubGlobal("matchMedia", media(true));
    click({ dataIndex: 0 });
    expect(onSelect).toHaveBeenCalledTimes(1);
    click({ dataIndex: 0 });
    expect(onSelect).toHaveBeenLastCalledWith(7);
  });

  it("rounds a share once, so a label says what the list below does", async () => {
    await show([stock(1, "89.8504"), stock(2, "10.1496")]);
    const pie = chart.setOption.mock.calls.map(([o]) => o).filter((o) => o.media && !o.xAxis).at(-1);
    expect(pie.series[0].label.formatter({ dataIndex: 1 })).toBe("Sample 2\n10.1%");
    expect(table()[1][1]).toBe("10.15%");
  });

  it("isn't there for a single stock", async () => {
    const { container } = await show([stock(1, "100.00")]);
    expect(container.textContent).toBe("");
  });
});
