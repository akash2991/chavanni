import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FilesPage, type FilesPageProps } from "./FilesPage";

const PANS = [
  { pan_id: "p1", pan: "ABCDE1234F", label: "Asha", is_primary: true },
  { pan_id: "p2", pan: "FGHIJ5678K", label: "Ravi", is_primary: false },
] as FilesPageProps["pans"];

function serve(answers: Record<string, () => Response>) {
  const mock = vi.fn((url: RequestInfo | URL) => {
    const found = Object.entries(answers).find(([path]) => String(url).startsWith(path));
    return Promise.resolve(found ? found[1]() : new Response("{}", { status: 404 }));
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}
const json = (body: object, status = 200) => () => new Response(JSON.stringify(body), { status });

const show = (over: Partial<FilesPageProps> = {}) =>
  render(
    <FilesPage
      tab="export"
      onTab={vi.fn()}
      pans={PANS}
      selectedPan=""
      onSelectPan={vi.fn()}
      availableFys={["2024-25"]}
      selectedFy="2024-25"
      onSelectFy={vi.fn()}
      sampleMode={false}
      privacy={false}
      onAddManual={vi.fn()}
      notice={null}
      onDataChanged={async () => undefined}
      onBankImported={vi.fn()}
      {...over}
    />
  );
const download = (name: string) => screen.queryByRole("link", { name: `Download: ${name}` });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Import & export: Export", () => {
  it("offers the family's files, and asks for a person where one is needed", () => {
    serve({});
    show();
    expect(download("Transactions")?.getAttribute("href")).toBe("/api/export/ledger.csv");
    expect(download("Full ledger archive")?.getAttribute("href")).toBe("/api/export/ledger.zip");
    expect(download("Dividends and interest")?.getAttribute("href")).toBe("/api/income.csv?fy=2024-25");
    expect(download("Tax pack")).toBeNull();
    expect(download("Schedule 112A")).toBeNull();
    expect(screen.getAllByText("Choose a person first")).toHaveLength(2);
  });

  it("keeps the person and year of the page before, without a PAN in any address", async () => {
    serve({ "/api/gains": json({ tax_pack_complete: false, tax_pack_missing_count: 2 }) });
    const { container } = show({ selectedPan: "p2", sampleMode: true });
    expect(download("Tax pack")?.getAttribute("href")).toBe("/api/tax-pack.zip?fy=2024-25&pan_id=p2");
    expect(download("Transactions")?.getAttribute("href")).toBe("/api/export/ledger.csv?pan_id=p2");
    expect(download("Schedule 112A")?.getAttribute("download")).toBe("chavanni_sample_schedule_112a_2024-25.csv");
    expect(download("Full ledger archive")?.getAttribute("href")).toBe("/api/export/ledger.zip");
    expect((await screen.findByTestId("tax-pack-status")).textContent).toBe("Incomplete: 2 things missing");
    expect(container.innerHTML).not.toMatch(/ABCDE1234F|FGHIJ5678K/);
  });

  it("chooses the only person by itself", async () => {
    serve({ "/api/gains": json({ tax_pack_complete: true, tax_pack_missing_count: 0 }) });
    show({ pans: PANS.slice(0, 1) });
    expect(download("Tax pack")).toBeTruthy();
    expect((await screen.findByTestId("tax-pack-status")).textContent).toBe("Complete");
  });

  it("stays on the page and says why when the tax pack can't be made", async () => {
    serve({
      "/api/gains": json({ tax_pack_complete: true, tax_pack_missing_count: 0 }),
      "/api/tax-pack.zip": json({ detail: "Could not build the tax pack." }, 500),
    });
    show({ selectedPan: "p1" });
    fireEvent.click(download("Tax pack")!);
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("Could not build the tax pack."));
    expect(download("Tax pack")).toBeTruthy();
  });
});

describe("Import & export: the other tabs", () => {
  it("reads bank statements, and says how tax papers are read", async () => {
    serve({ "/api/bank/overview": json({ owners: [], accounts: [] }) });
    show({ tab: "bank" });
    expect(await screen.findByRole("button", { name: "Choose files" })).toBeTruthy();
    expect(screen.getByText("chavanni tax-documents import FOLDER")).toBeTruthy();
  });

  it("opens the form for one transaction, and says what it saved", async () => {
    serve({ "/api/nps/summary": json({ accounts: [], holdings: [], events: [] }), "/api/meta": json({ pans: [] }) });
    const onAddManual = vi.fn();
    show({ tab: "add", onAddManual, notice: "Added a buy." });
    expect(screen.getByRole("status").textContent).toBe("Added a buy.");
    fireEvent.click(screen.getByRole("button", { name: "Add transaction / asset" }));
    expect(onAddManual).toHaveBeenCalledOnce();
    expect(await screen.findByRole("switch", { name: "Download NPS NAVs automatically" })).toBeTruthy();
  });

  it("asks whose broker account a funds statement is before saving", async () => {
    const file = {
      file_name: "funds.xlsx", token: "t1", kind: "broker", bank: "Zerodha", last4: null,
      owner_label: null, period_from: "2025-04-01", period_to: "2026-03-31", opening: "0.00",
      money_in: "5000.00", money_out: "0.00", closing: "5000.00", row_count: 1, new_count: 1,
      already_saved: 0, needs_owner: true, notes: [], problems: [],
    };
    const bad = { ...file, file_name: "bad.xlsx", token: null, needs_owner: false, problems: ["Row 7: no."] };
    serve({
      "/api/bank/overview": json({ owners: [], accounts: [] }),
      "/api/bank/import/preview": json({ files: [file, bad] }),
    });
    show({ tab: "bank" });
    fireEvent.change(await screen.findByLabelText("Bank statement files"), {
      target: { files: [new File(["x"], "funds.xlsx")] },
    });
    expect(await screen.findByText("Row 7: no.")).toBeTruthy();
    const save = screen.getByRole("button", { name: "Save 1 file" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
  });
});
