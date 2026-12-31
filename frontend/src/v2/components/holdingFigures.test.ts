import { describe, expect, it } from "vitest";
// The server's own test (tests/portfolio/test_holdings_total.py) gives the same totals for these rows.
import cases from "../../../../tests/fixtures/holdings_totals.json";
import { rowTotals, RUPEES, totalsFor, type Holding } from "./holdingFigures";

const VIEWS = { original: { choice: "original", usdRate: null }, INR: RUPEES } as const;

describe.each(cases)("$name", ({ rows, totals }) => {
  const held = rows as unknown as Holding[];
  it.each(["original", "INR"] as const)("adds up to the server's total, in %s", (name) => {
    const here = rowTotals(held, VIEWS[name]);
    const server = totalsFor(held, VIEWS[name], totals);
    for (const figure of ["netWorth", "invested", "gain", "gainPct"] as const) {
      if (server[figure] === null) expect(here[figure]).toBeNull();
      else expect(here[figure]).toBeCloseTo(server[figure], 4);
    }
    expect(here).toMatchObject({
      currency: server.currency, costUnknownCount: server.costUnknownCount, unpricedCount: server.unpricedCount,
    });
  });
});

it("takes the server's total only for all of its rows", () => {
  const [{ rows, totals }] = cases;
  const held = rows as unknown as Holding[];
  const server = { ...totals, inr: { ...totals.inr, value: "7.00" } };
  expect(totalsFor(held, RUPEES, server).netWorth).toBe(7);
  expect(totalsFor(held.slice(0, 1), RUPEES, server).netWorth).toBe(1500.25);
});
