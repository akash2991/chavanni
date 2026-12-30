import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useCurrencyChoice } from "../../hooks/useCurrencyChoice";
import { CurrencyContext, tableRupees, type CurrencyView } from "../../lib/currency";
import { fmtCompactInr } from "../../lib/compact";
import { buildMonthlyCashflowOption } from "../../adapted/lib/overviewCharts";
import type { ChartTokens } from "../../../charts/theme";
import { CurrencySwitch, KeepsCurrency } from "./CurrencySwitch";
import { DualMoney } from "./DualMoney";
import { Money } from "../../../components/money/Money";

const usdRate = { rate: 80, date: "2020-12-23", source: "SBI" };
const usd: CurrencyView = { choice: "USD", usdRate };
const inr: CurrencyView = { choice: "INR", usdRate };

const shown = (view: CurrencyView, node: React.ReactElement) =>
  render(<CurrencyContext.Provider value={view}>{node}</CurrencyContext.Provider>).container;

describe("amounts under the currency switch", () => {
  it("converts rupees to dollars at the latest rate, with US grouping, and says so", () => {
    const box = shown(usd, <Money value="80000000" privacy={false} signed showArrow pct="2.4" />);
    expect(box.textContent).toBe("▲ +$1,000,000.00 (+2.4%)");
    expect(box.querySelector("[title]")?.getAttribute("title")).toContain("converted at today's rate");
    expect(shown(usd, <Money value="96000000" privacy={false} compact />).textContent).toBe("$1.2M");
    expect(shown(usd, <Money value={null} privacy={false} />).textContent).toBe("—");
  });

  it("converts dollars to rupees, and leaves a currency without a rate alone", () => {
    expect(shown(inr, <Money value="10" currency="USD" privacy={false} />).textContent).toBe("₹800");
    expect(shown(inr, <Money value="10" currency="EUR" privacy={false} />).textContent).toBe("EUR 10");
    expect(shown(usd, <Money value="10" currency="USD" privacy={false} />).textContent).toBe("$10");
  });

  it("shows one of a US holding's two real figures and converts neither", () => {
    const holding = (
      <DualMoney value="900" pct="5" native="10" nativePct="4" nativeCurrency="USD" privacy={false} />
    );
    expect(shown(usd, holding).textContent).toBe("$10.00 (+4.0%)");
    expect(shown(inr, holding).textContent).toBe("₹900 (+5.0%)");
  });

  it("masks amounts in the shown currency, with no amount in the tooltip", () => {
    const box = shown(usd, <Money value="1234" privacy />);
    expect(box.textContent).toBe("$ •••••");
    expect(box.innerHTML).not.toMatch(/1,?234|15\.4/);
    expect(fmtCompactInr(5000, true, usd)).toBe("$••••");
  });

  it("shortens dollars in thousands and millions, never lakh or crore", () => {
    expect(fmtCompactInr(3_624_000, false, usd)).toBe("$45.3K");
    expect(fmtCompactInr(-96_000_000, false, usd)).toBe("−$1.2M");
    expect(fmtCompactInr(79_999_999, false, usd)).toBe("$1.0M");
    expect(fmtCompactInr(40, false, usd)).toBe("$0.50");
    expect(fmtCompactInr(3_624_000, false)).toBe("₹36.24 L");
    expect(tableRupees("100000", false, usd)).toBe("1,250.00");
    expect(tableRupees("100000", false, inr)).toBe("1,00,000");
  });

  it("draws charts in dollars", () => {
    const months = [{ month_key: "x", label: "Jan", inflow: "8000", outflow: "800", net: "7200", unclear: false }];
    const option = buildMonthlyCashflowOption(months, false, "inout", usd)({} as ChartTokens);
    expect(option.series.map((s) => s.data)).toEqual([[100], [-10]]);
    expect(option.yAxis.axisLabel.formatter(100)).toBe("$100");
  });

  it("keeps rupees on a page that ignores the switch, and says so", () => {
    const page = (
      <KeepsCurrency note="Always rupees here.">
        <Money value="900" privacy={false} />
      </KeepsCurrency>
    );
    expect(shown(usd, page).textContent).toBe("Always rupees here.₹900");
    expect(shown({ choice: "original", usdRate }, page).textContent).toBe("₹900");
  });
});

describe("the switch", () => {
  const answer = (recent_rates: unknown[]) =>
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ recent_rates }), {
        headers: { "Content-Type": "application/json" },
      }))
    );
  const latest = {
    base: "USD", quote: "INR", as_of: "2020-12-23", rate: "80.00",
    source: "sbi_tt_buy", source_label: "SBI TT buying rate",
  };
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("starts on original currencies and remembers a choice on this device", async () => {
    answer([latest]);
    const { result, unmount } = renderHook(() => useCurrencyChoice(true, 0));
    expect(result.current.view.choice).toBe("original");
    await waitFor(() => expect(result.current.view.usdRate).toEqual(usdRate));
    act(() => result.current.choose("USD"));
    expect(result.current.view.choice).toBe("USD");
    unmount();
    const again = renderHook(() => useCurrencyChoice(true, 0));
    await waitFor(() => expect(again.result.current.view.choice).toBe("USD"));
  });

  it("falls back to original currencies, with the reason, when there is no rate", async () => {
    localStorage.setItem("chavanni_currency", "USD");
    answer([]);
    const { result } = renderHook(() => useCurrencyChoice(true, 0));
    await waitFor(() => expect(result.current.noRateReason).toMatch(/No exchange rate/));
    expect(result.current.view.choice).toBe("original");
    render(<CurrencySwitch {...result.current} layout="row" />);
    expect(screen.getAllByRole("button", { name: "US dollars" })[0].hasAttribute("disabled")).toBe(true);
  });

  it("names each choice in words and gives the rate and its date", () => {
    const choose = vi.fn();
    const { container } = render(
      <>
        <CurrencySwitch view={usd} noRateReason={null} choose={choose} layout="row" />
        <CurrencySwitch view={usd} noRateReason={null} choose={choose} layout="button" />
      </>
    );
    expect(container.textContent).toContain("$1 = ₹80.00 · SBI · 23 Dec 2020");
    fireEvent.click(screen.getByRole("button", { name: "Rupees" }));
    expect(choose).toHaveBeenCalledWith("INR");
    expect(screen.getByRole("button", { name: "Currency: US dollars" })).toBeTruthy();
  });
});
