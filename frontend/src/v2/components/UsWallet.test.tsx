import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { YEAR } from "../testRange";
import { UsWallet } from "./UsWallet";

const wallet = (more: object = {}) => ({
  pan_id: "p1",
  label: "Asha",
  broker: "Sample US Broker",
  instrument_id: 7,
  balance: "325.75",
  balance_inr: "29317.50",
  last_entry: "2025-06-04",
  counted: true,
  problems: [],
  replaced: [],
  deposited: "500.00",
  sold: "120.00",
  dividends: "7.50",
  tax_withheld: "2.50",
  interest: "0.00",
  bought: "300.00",
  fees: "1.75",
  withdrawn: "0.00",
  entry_count: 12,
  ...more,
});
const RAVI = wallet({
  pan_id: "p2",
  label: "Ravi",
  balance: "-20.00",
  balance_inr: "-1800.00",
  counted: false,
  problems: ["The balance falls below zero on 2025-06-02."],
  replaced: [],
});
const list = (wallets: object[], more: object = {}) => ({
  wallets,
  total: "325.75",
  total_inr: "29317.50",
  fx_rate: "90.0000",
  fx_rate_date: "2025-06-04",
  errors: [],
  ...more,
});
const entry = (more: object) => ({
  day: "2025-06-04", kind: "deposit", name: null, money_in: null, money_out: null, fees: "0.00",
  tax_withheld: "0.00", balance: "325.75", ...more,
});
const STATEMENT = {
  entries: [
    entry({ kind: "dividend", name: "Sample Co", money_in: "7.50", tax_withheld: "2.50" }),
    entry({ kind: "buy", name: "Sample Co", money_out: "301.50", fees: "1.50", balance: "198.50" }),
  ],
  total_count: 12,
  range: YEAR,
  opening: "20.00",
  parts: wallet(),
};

function serve(wallets: object, statement: object = STATEMENT) {
  const mock = vi.fn((url: RequestInfo | URL) =>
    Promise.resolve(
      new Response(JSON.stringify(String(url).includes("/statement") ? statement : wallets))
    )
  );
  vi.stubGlobal("fetch", mock);
  return mock;
}

const card = (props: { panId?: string; privacy?: boolean; instrumentId?: number } = {}) => (
  <UsWallet panId="" bucket="all" refreshToken={1} privacy={false} {...props} />
);

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("UsWallet", () => {
  it("shows each balance in dollars, and what is wrong with an incomplete one", async () => {
    serve(list([wallet({ replaced: [{ instrument_id: 3, name: "Broker cash" }] }), RAVI]));
    const { container } = render(card());
    await screen.findByText("Asha");
    const [asha, ravi] = screen.getAllByRole("listitem");
    expect(asha.textContent).toContain("$325.75");
    expect(asha.textContent).toMatch(/Sample US Broker · last entry 4 Jun 2025/);
    expect(asha.textContent).toMatch(/“Broker cash”, entered by hand, is no longer counted/);
    expect(ravi.textContent).toMatch(/−\$20\.00.*not in net worth.*falls below zero/);
    expect(container.textContent).toMatch(/Total without 1 incomplete\$325\.75Worked out/);
    expect(container.textContent).toMatch(/Worked out from your files/);
  });

  it("opens into the parts and a statement in pages", async () => {
    const mock = serve(list([wallet()]));
    render(card());
    fireEvent.click(await screen.findByRole("button", { name: /^Asha/ }));
    expect((await screen.findByText("Deposited")).parentElement?.textContent).toContain("+ $500.00");
    expect(screen.queryByText("Withdrawn")).toBeNull();
    expect(screen.getByText("Balance before").parentElement?.textContent).toContain("$20.00");
    expect(screen.getByText("28 Dec 2025 to 28 Dec 2026")).toBeTruthy();
    const table = screen.getByRole("table", { name: "US wallet statement, Asha" });
    const buy = await within(table).findByRole("row", { name: /Bought Sample Co/ });
    expect(within(buy).getAllByRole("cell").map((c) => c.textContent)).toEqual([
      "4 Jun 2025", "Bought Sample CoIncludes $1.50 fees", "", "$301.50", "$198.50",
    ]);
    expect(within(table).getByRole("row", { name: /After \$2\.50 tax withheld/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Older" }));
    await waitFor(() => expect(String(mock.mock.lastCall?.[0])).toContain("offset=10"));
    expect(screen.getByText("11–12 of 12")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Older" }) as HTMLButtonElement).disabled).toBe(true);
    // Another range starts from its newest entry.
    fireEvent.click(screen.getByRole("button", { name: "ALL" }));
    await waitFor(() => expect(String(mock.mock.lastCall?.[0])).toMatch(/offset=0&period=ALL$/));
  });

  it("hides every amount in privacy mode", async () => {
    serve(list([wallet(), RAVI]));
    const { container } = render(card({ privacy: true }));
    fireEvent.click(await screen.findByRole("button", { name: /^Asha/ }));
    await screen.findByRole("row", { name: /Bought/ });
    const rate = "$1 = ₹90.00";
    expect(container.textContent?.replace(rate, "")).not.toMatch(/[₹$]\s?\d/);
  });

  it("opens the one wallet of a holding", async () => {
    serve(list([wallet(), wallet({ label: "Ravi", instrument_id: 8 })]));
    render(card({ instrumentId: 7 }));
    expect(await screen.findByRole("table", { name: "US wallet statement, Asha" })).toBeTruthy();
    expect(screen.queryByText("Ravi")).toBeNull();
  });

  it("shows nothing without a wallet, and why when the saved list is damaged", async () => {
    const mock = serve(list([], { total: null, total_inr: null }));
    const { container, unmount } = render(card());
    await waitFor(() => expect(mock).toHaveBeenCalled());
    await Promise.resolve();
    expect(container.textContent).toBe("");
    unmount();
    serve(list([], { total: null, total_inr: null, errors: ["The saved list is not valid JSON."] }));
    render(card());
    expect(await screen.findByText("The saved list is not valid JSON.")).toBeTruthy();
  });

  it("asks for the selected person, and offers another try after an error", async () => {
    const mock = vi.fn().mockRejectedValueOnce(new Error("offline"));
    vi.stubGlobal("fetch", mock);
    render(card({ panId: "p1" }));
    await screen.findByText("US wallet couldn't be loaded");
    expect(String(mock.mock.calls[0][0])).toBe("/api/us-wallet?bucket=all&pan_id=p1");
    mock.mockResolvedValueOnce(new Response(JSON.stringify(list([wallet()]))));
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Asha")).toBeTruthy();
  });
});
