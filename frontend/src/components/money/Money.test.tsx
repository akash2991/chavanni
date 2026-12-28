import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { formatIndianNumber, Money, ReturnBadge } from "./Money";

describe("Money formatting", () => {
  it("uses Indian grouping for exact rupee figures", () => {
    render(<Money value="42138560.00" privacy={false} />);
    expect(screen.getByText("₹4,21,38,560")).toBeTruthy();
    expect(formatIndianNumber(1234567.8, { decimals: 2 })).toBe("12,34,567.80");
  });

  it("uses compact lakh and crore labels for Overview figures", () => {
    const { rerender } = render(<Money value="1250000" privacy={false} compact />);
    expect(screen.getByText("₹12.50 L")).toBeTruthy();
    rerender(<Money value="42138560" privacy={false} compact />);
    expect(screen.getByText("₹4.21 Cr")).toBeTruthy();
  });

  it("promotes compact Indian boundaries without overflowing to 100.00 L", () => {
    expect(formatIndianNumber(9999499, { compact: true })).toBe("99.99 L");
    expect(formatIndianNumber(9999500, { compact: true })).toBe("1.00 Cr");
    expect(formatIndianNumber(9999999, { compact: true })).toBe("1.00 Cr");
    expect(formatIndianNumber(99999.49, { compact: true })).toBe("99,999");
    expect(formatIndianNumber(99999.5, { compact: true })).toBe("1.00 L");
    expect(formatIndianNumber(99999.99, { compact: true, decimals: 2 })).toBe("99,999.99");
    expect(formatIndianNumber(99999.995, { compact: true, decimals: 2 })).toBe("1.00 L");
  });

  it("rounds compact lakh and crore midpoints half-up to match Python", () => {
    expect(formatIndianNumber(100499.99, { compact: true })).toBe("1.00 L");
    expect(formatIndianNumber(100500, { compact: true })).toBe("1.01 L");
    expect(formatIndianNumber(101500, { compact: true })).toBe("1.02 L");
    expect(formatIndianNumber(125500, { compact: true })).toBe("1.26 L");
    expect(formatIndianNumber(9999499.99, { compact: true })).toBe("99.99 L");
    expect(formatIndianNumber(9999500, { compact: true })).toBe("1.00 Cr");
    expect(formatIndianNumber(10049999.99, { compact: true })).toBe("1.00 Cr");
    expect(formatIndianNumber(10050000, { compact: true })).toBe("1.01 Cr");
    expect(formatIndianNumber(10150000, { compact: true })).toBe("1.02 Cr");
    expect(formatIndianNumber(-100500, { compact: true })).toBe("1.01 L");
    expect(formatIndianNumber(-10050000, { compact: true })).toBe("1.01 Cr");

    const { rerender } = render(<Money value="-100500" privacy={false} compact />);
    expect(screen.getByText("−₹1.01 L").getAttribute("title")).toBe("−₹1,00,500");

    rerender(<Money value="-10050000" privacy={false} compact />);
    expect(screen.getByText("−₹1.01 Cr").getAttribute("title")).toBe("−₹1,00,50,000");
  });

  it("shows exact Indian-grouped tooltip titles only when abbreviated and not private", () => {
    const { rerender } = render(<Money value="35029667" privacy={false} compact />);
    expect(screen.getByText("₹3.50 Cr").getAttribute("title")).toBe("₹3,50,29,667");

    rerender(<Money value="9999999" privacy={false} compact />);
    expect(screen.getByText("₹1.00 Cr").getAttribute("title")).toBe("₹99,99,999");

    rerender(<Money value="8976993" privacy={false} compact signed showArrow pct="25.6" />);
    expect(screen.getByText("▲ +₹89.77 L (+25.6%)").getAttribute("title")).toBe("+₹89,76,993");

    rerender(<Money value="-157326" privacy={false} compact signed showArrow />);
    expect(screen.getByText("▼ −₹1.57 L").getAttribute("title")).toBe("−₹1,57,326");

    rerender(<Money value="45230" privacy={false} compact />);
    expect(screen.getByText("₹45,230").getAttribute("title")).toBeNull();

    rerender(<Money value="35029667" privacy={true} compact signed showArrow pct="25.6" />);
    const hidden = screen.getByLabelText("amount hidden");
    expect(hidden.textContent).toBe("▲ ₹ ••••• (+25.6%)");
    expect(hidden.getAttribute("title")).toBeNull();
  });

  it("does not apply L/Cr compact formatting to USD amounts", () => {
    render(<Money value="1250000" privacy={false} compact currency="USD" />);
    const el = screen.getByText("$1,250,000");
    expect(el.getAttribute("title")).toBeNull();
  });

  it("shows signed changes with arrow and percentage", () => {
    render(<Money value="12430" privacy={false} signed showArrow pct="2.4" />);
    expect(screen.getByText("▲ +₹12,430 (+2.4%)")).toBeTruthy();
  });

  it("keeps the percentage's place in a table column, also when there is none", () => {
    const { container, rerender } = render(
      <Money value="12430" privacy={false} signed showArrow pct="2.4" inColumn />
    );
    expect(container.textContent).toBe("▲ +₹12,430 +2.4%");
    const place = container.querySelector(".min-w-15");
    expect(place?.textContent).toBe("+2.4%");
    rerender(<Money value="12430" privacy={false} signed showArrow pct={null} inColumn />);
    expect(container.querySelector(".min-w-15")?.textContent).toBe("");
    rerender(<Money value="12430" privacy={true} signed showArrow pct="2.4" inColumn />);
    expect(container.textContent).toBe("▲ ₹ ••••• +2.4%");
  });

  it("shows unknown or unavailable amounts as an em dash, never zero", () => {
    const { rerender } = render(<Money value={null} privacy={false} />);
    expect(screen.getByText("—").getAttribute("title")).toBe("Price or value unavailable");
    rerender(<Money value={undefined} privacy={false} />);
    expect(screen.getByText("—")).toBeTruthy();
    rerender(<Money value={"not-a-number"} privacy={false} />);
    expect(screen.getByText("—")).toBeTruthy();
  });

  it("hides every rupee amount in privacy mode but keeps the percentage", () => {
    render(<Money value="1234" privacy={true} signed showArrow pct="2.4" />);
    const hidden = screen.getByLabelText("amount hidden");
    expect(hidden.textContent).toBe("▲ ₹ ••••• (+2.4%)");
    expect(hidden.textContent).not.toContain("1,234");
  });
});

describe("ReturnBadge", () => {
  it("labels returns with their kind and shows the direction with a glyph", () => {
    const { container, rerender } = render(<ReturnBadge kind="TWR" ratePct="12.34" />);
    expect(container.textContent).toContain("▲ +12.3% p.a.");
    expect(container.textContent).toContain("TWR · portfolio");
    rerender(<ReturnBadge kind="XIRR" ratePct="-5" annualised={false} compact />);
    expect(container.textContent).toBe("▼ −5.0%");
  });

  it("never says p.a. for a return that isn't yearly, in a column either", () => {
    const { container, rerender } = render(<ReturnBadge kind="XIRR" ratePct="12.3" compact inColumn />);
    expect(container.textContent).toBe("▲ +12.3% p.a.");
    rerender(<ReturnBadge kind="XIRR" ratePct="12.3" annualised={false} compact inColumn />);
    expect(container.textContent).not.toContain("p.a.");
  });

  it("shows an em dash for an unknown return, or Left out with its explanation", () => {
    const { rerender } = render(<ReturnBadge kind="XIRR" ratePct={null} />);
    expect(screen.getByText("—")).toBeTruthy();
    rerender(
      <ReturnBadge
        kind="XIRR"
        ratePct={null}
        leftOutNote="Left out of returns: a sale has no known price."
      />
    );
    const leftOut = screen.getByLabelText(
      "XIRR left out. Left out of returns: a sale has no known price."
    );
    expect(leftOut.textContent).toBe("Left out");
  });
});
