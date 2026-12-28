// @vitest-environment jsdom
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CurrencyContext } from "../../lib/currency";
import { DualMoney, FxRateNote } from "./DualMoney";

const text = (node: React.ReactElement) => render(node).container.textContent;

describe("DualMoney", () => {
  const gain = {
    value: "12345",
    pct: "15.2",
    native: "-120.5",
    nativePct: "-3.1",
    nativeCurrency: "USD",
    signed: true,
    showArrow: true,
  };

  it("shows only the dollar figure, with its own percentage", () => {
    expect(text(<DualMoney {...gain} privacy={false} />)).toBe("▼ −$120.50 (−3.1%)");
  });

  it("hides the amount in privacy mode", () => {
    const shown = text(<DualMoney {...gain} privacy />) ?? "";
    expect(shown).toContain("$ •••••");
    expect(shown).not.toMatch(/120|12,345/);
  });

  it("says a rate is missing instead of showing dollars as rupees, and shows rupees without dollars", () => {
    const noRate = <DualMoney value={null} native="10" nativeCurrency="USD" privacy={false} />;
    expect(text(noRate)).toBe("$10.00");
    const { container } = render(
      <CurrencyContext.Provider value={{ choice: "INR", usdRate: null }}>{noRate}</CurrencyContext.Provider>
    );
    expect(container.textContent).toBe("—");
    expect(container.querySelector("[title*='exchange rate is missing']")).toBeTruthy();
    expect(text(<DualMoney value="900" native={null} nativeCurrency="USD" privacy={false} />)).toBe(
      "₹900"
    );
    expect(text(<DualMoney value="900" native="900" nativeCurrency="INR" privacy={false} />)).toBe(
      "₹900"
    );
  });
});

describe("FxRateNote", () => {
  it("shows the rate and its date, or nothing when there is none", () => {
    expect(text(<FxRateNote currency="USD" rate="92.4800" date="2020-12-23" />)).toBe(
      "$1 = ₹92.48 · 23 Dec 2020"
    );
    expect(text(<FxRateNote currency="USD" rate={null} date={null} />)).toBe("");
  });
});
