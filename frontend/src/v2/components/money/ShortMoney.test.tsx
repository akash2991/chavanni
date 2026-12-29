import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { CurrencyContext, type CurrencyView } from "../../lib/currency";
import { ShortMoney } from "./ShortMoney";

afterEach(cleanup);

const IN_DOLLARS: CurrencyView = { choice: "USD", usdRate: { rate: 90, date: "2026-12-24", source: "SBI" } };
const show = (money: React.ReactElement, view?: CurrencyView) =>
  render(view ? <CurrencyContext.Provider value={view}>{money}</CurrencyContext.Provider> : money).container;
const seen = (box: HTMLElement) => box.querySelector("[aria-hidden]")?.textContent;
const said = (box: HTMLElement) => box.querySelector(".sr-only")?.textContent;

describe("ShortMoney", () => {
  it("is short to look at, and exact on hover, on focus and for a screen reader", () => {
    const box = show(<ShortMoney reach value="35200000" privacy={false} signed pct="4.2" />);
    expect(seen(box)).toBe("+₹3.52 Cr (+4.2%)");
    expect(said(box)).toBe("+₹3,52,00,000 (+4.2%)");
    expect(box.querySelector("[aria-hidden] [title]")?.getAttribute("title")).toBe("+₹3,52,00,000");
    expect(box.firstElementChild?.getAttribute("tabindex")).toBe("0");
  });

  it("says an amount once where nothing is shortened, isn't known or is hidden", () => {
    expect(show(<ShortMoney value="99999" privacy={false} />).textContent).toBe("₹99,999");
    expect(show(<ShortMoney value={null} privacy={false} />).textContent).toBe("—");
    expect(show(<ShortMoney reach value="35200000" privacy />).textContent).toBe("₹ •••••");
  });

  it("follows the dollar view, and keeps a holding's own dollars exact", () => {
    const box = show(<ShortMoney value="9000000" privacy={false} />, IN_DOLLARS);
    expect([seen(box), said(box)]).toEqual(["$100.0K", "$100,000.00"]);
    expect(box.querySelector("[title]")?.getAttribute("title")).toMatch(/^\$100,000\.00 · Approximate/);
    const own = <ShortMoney value="9000000" native="100000.00" nativeCurrency="USD" privacy={false} />;
    expect(show(own).textContent).toBe("$100,000.00");
  });
});
