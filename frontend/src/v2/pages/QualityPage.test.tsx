import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { QualityPage } from "./QualityPage";

type Schemas = components["schemas"];
type Tally = Schemas["TallyPayload"];

const NAMES = ["Unknown", "Estimated", "Inferred", "Documented", "Proven"];

/** `amounts` and `counts` from level 5 down to 1. */
const tally = (amounts: number[], counts: number[], more: Partial<Tally> = {}): Tally => ({
  count: counts.reduce((a, b) => a + b, 0), amount: String(amounts.reduce((a, b) => a + b, 0)),
  sure_pct: "40.0", unsure_pct: "25.0", without_amount: 0,
  levels: amounts.map((amount, i) => ({
    level: 5 - i, name: NAMES[4 - i], meaning: "What it means.", count: counts[i], amount: String(amount),
  })),
  ...more,
});

const LINE: Schemas["WorkPayload"] = {
  key: "a1", area: "bank", name: "To SAMPLE SHOP", level: 3, level_name: "Inferred", count: 2, amount: "48000.00",
  difference: null, without_amount: 0, part: "What it was for", reason: "A saved rule for this payee.", sources: [],
  who: "answer", step: "Say whether this is Shopping", link: "/bank?find=SAMPLE", examples: [],
  confirm_txn_ids: [4, 5], confirm_category: "shopping",
};

const serve = (areas: Schemas["AreaPayload"][]) => {
  const whole = tally([400, 0, 350, 150, 100], [1, 0, 2, 1, 1]);
  const report = {
    levels: { held: whole, moved: whole, areas, people: [], years: [] }, days: [], rated_checks: ["price_missing"],
    range: { period: "ALL", start: null, end: "2026-01-31", data_from: null },
  };
  const mock = vi.fn((url: string, _init?: RequestInit) => Promise.resolve(new Response(JSON.stringify(
    String(url).startsWith("/api/confidence/work") ? { items: [LINE], total: 1 }
      : String(url).startsWith("/api/confidence") ? report : { changed: 2, undo: "t" }
  ))));
  vi.stubGlobal("fetch", mock);
  return mock;
};

const AREAS: Schemas["AreaPayload"][] = [
  { area: "bank", name: "Bank payments", tally: tally([0, 0, 48000, 0, 700], [0, 0, 2, 0, 1]) },
  { area: "net_worth", name: "Net worth", tally: tally([0, 0, 0, 0, 0], [0, 0, 0, 0, 1], { amount: null, without_amount: 1 }) },
];

const page = (privacy = false) => (
  <QualityPage owner="" privacy={privacy} onNavigate={() => {}} data={{ items: [] } as unknown as Schemas["DataHealthResponse"]} />
);

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("QualityPage", () => {
  it("lists what is in the part of a bar that was pressed", async () => {
    const mock = serve(AREAS);
    render(page());
    const part = await screen.findByRole("button", { name: "Bank payments: 3 Inferred, 2 items" });
    expect(screen.queryByRole("button", { name: /Bank payments: 5/ })).toBeNull();
    fireEvent.click(part);
    expect(await screen.findByRole("heading", { name: "Bank payments: 3 Inferred" })).toBeTruthy();
    expect(part.getAttribute("aria-pressed")).toBe("true");
    await waitFor(() =>
      expect(mock.mock.calls.some(([url]) => String(url).includes("area=bank&level=3"))).toBe(true)
    );
    fireEvent.click(part);
    expect(await screen.findByRole("heading", { name: "Settle these first" })).toBeTruthy();
  });

  it("shows — for an amount that nobody knows, and never ₹0", async () => {
    serve(AREAS);
    render(page());
    const bars = await screen.findByRole("list", { name: "How sure each area is" });
    expect(bars.textContent).toContain("—");
    expect(bars.textContent).not.toMatch(/₹0(?!\d)/);
  });

  it("a yes is about the listed payments only", async () => {
    const mock = serve(AREAS);
    render(page());
    fireEvent.click(await screen.findByRole("button", { name: "Yes, this is right: To SAMPLE SHOP" }));
    await waitFor(() => {
      const call = mock.mock.calls.find(([url]) => url === "/api/bank/decisions");
      expect(JSON.parse(String(call?.[1]?.body))).toMatchObject({ txn_ids: [4, 5], category: "shopping", always: false });
    });
  });

  it("hides amounts in privacy mode", async () => {
    serve(AREAS);
    const { container } = render(page(true));
    await screen.findByText(/A saved rule/);
    expect(container.textContent).not.toMatch(/48,?000|48\.7|SAMPLE SHOP/);
  });

  it("says what to do when there is nothing yet", async () => {
    serve([]);
    render(page());
    expect(await screen.findByText("Nothing to check yet")).toBeTruthy();
    expect(screen.queryByText("Settle these first")).toBeNull();
  });
});
