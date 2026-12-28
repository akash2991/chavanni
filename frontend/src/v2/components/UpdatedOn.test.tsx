import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DataAgeList } from "./DataAgeList";
import { DataAgeProvider, UpdatedOn } from "./UpdatedOn";

const source = (more: object) => ({
  owner_id: "p1", owner: "Asha", name: "Sample Bank ••4321", up_to: "2026-12-10", basis: "stated", days: 40,
  limit_days: 35, old: true, added_on: "2026-12-19", file_id: "bank-1", file_name: "asha.xlsx", ...more,
});
const answer = {
  as_of: "2026-12-20",
  sources: [
    source({ name: "Sample broker", up_to: null, basis: null, days: null, old: false, file_name: "a.csv" }),
    source({}),
  ],
  holdings: {},
  groups: {},
  asset_types: {}, investment_types: {}, assets: {},
  people: { p1: { up_to: "2026-12-10", days: 40, old: true, not_known: 1, sources: [0, 1] } },
  bank_accounts: {},
};

let ok = true;
beforeEach(() => {
  ok = true;
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(ok ? answer : {}), { status: ok ? 200 : 500 })));
});
afterEach(() => vi.unstubAllGlobals());

const show = (id: string, privacy = false) =>
  render(
    <DataAgeProvider token={{}} privacy={privacy}>
      <UpdatedOn of="people" id={id} subject="Asha" fallback="Balance on 10 Dec" />
    </DataAgeProvider>
  );

describe("UpdatedOn", () => {
  it("says the oldest day, its age and what isn't known, and opens to the files", async () => {
    show("p1");
    const line = await screen.findByText(/Updated 10 Dec/);
    expect(line.textContent).toContain(", Asha · 40 days ago · 1 without a date");
    screen.getByText("Old");
    const details = line.closest("details")!;
    details.open = true;
    fireEvent(details, new Event("toggle"));
    await screen.findByText(/asha\.xlsx/);
    expect(screen.getAllByRole("button", { name: "View original" })).toHaveLength(2);
  });

  it("keeps the fallback for something it knows nothing about, or when it can't be loaded", async () => {
    const { unmount } = show("p2");
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    screen.getByText("Balance on 10 Dec");
    unmount();
    ok = false;
    show("p1");
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    screen.getByText("Balance on 10 Dec");
  });
});

describe("DataAgeList", () => {
  it("shows a dash for an unknown day and hides file names and digits in privacy mode", async () => {
    render(<DataAgeList panId="" token={{}} privacy />);
    const table = await screen.findByRole("table", { name: "How old is my data" });
    expect(table.textContent).toContain("The file doesn't say up to which day it goes");
    expect(table.textContent).toContain("40 days ago");
    expect(table.textContent).not.toContain("asha.xlsx");
    expect(table.textContent).not.toContain("4321");
    expect(screen.getAllByRole("cell", { name: "—" })).toHaveLength(1);
  });

  it("starts with the first rows of a long list and opens to all of them", async () => {
    const sources = Array.from({ length: 12 }, (_, i) => source({ name: `Sample source ${i + 1}` }));
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ ...answer, sources }))));
    render(<DataAgeList panId="" token={{}} privacy={false} />);
    const rows = () => screen.getAllByRole("row").length - 1;
    fireEvent.click(await screen.findByRole("button", { name: "Show all 12" }));
    expect(rows()).toBe(12);
    fireEvent.click(screen.getByRole("button", { name: "Show fewer" }));
    expect(rows()).toBe(8);
  });
});
