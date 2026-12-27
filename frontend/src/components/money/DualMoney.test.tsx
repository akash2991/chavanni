// @vitest-environment jsdom
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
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

  it("puts the dollar figure first, each with its own percentage", () => {
    expect(text(<DualMoney {...gain} privacy={false} />)).toBe("▼ −$120.50 (−3.1%)+₹12,345 (+15.2%)");
  });

  it("hides both amounts in privacy mode", () => {
    const shown = text(<DualMoney {...gain} privacy />) ?? "";
    expect(shown).toContain("$ •••••");
    expect(shown).toContain("₹ •••••");
    expect(shown).not.toMatch(/120|12,345/);
  });

  it("shows — for unknown rupees under known dollars, and only rupees without dollars", () => {
    expect(text(<DualMoney value={null} native="10" nativeCurrency="USD" privacy={false} />)).toBe(
      "$10.00—"
    );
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
