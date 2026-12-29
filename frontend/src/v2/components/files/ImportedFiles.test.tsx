import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { InboxImportState } from "../../../hooks/useInboxImport";
import { ApiError } from "../../../lib/api";
import type { ImportFileDto, LostEditDetail, UndoResult } from "../../../lib/inbox";
import { filesTabIn, movedTab } from "../../lib/filesPage";
import { ImportedFiles } from "./ImportedFiles";

const imported = (id: number, more: Partial<ImportFileDto> = {}): ImportFileDto => ({
  id, filename: `trades-${id}.csv`, source_kind: "zerodha_tradebook", parser_version: "v2", imported_at: `2026-01-0${id}T05:00:00Z`,
  status: "committed", event_count: 2, transcribed_by_agent: false, auto_applied: false, producer_label: null, rows_not_added: [], ...more,
});
const IMPORTS = [
  imported(1, { rows_not_added: ["Credit Interest of $123.45 was not added.", "Row of ABCDE1234F."] }),
  imported(2, { status: "reversed" }),
];
const saved = (more: object) => ({
  kind: "bank", file_id: "bank-1", file_name: "asha.xlsx", owner: "Asha", source: "HDFC Bank ••1111",
  imported_at: "2026-02-01T05:00:00Z", period_from: "2025-04-01", period_to: "2026-03-31", ...more,
});
const SAVED = [
  ...IMPORTS.map((i) => saved({ kind: "ledger", file_id: `import-${i.id}`, file_name: i.filename, source: i.source_kind, imported_at: i.imported_at })),
  saved({}),
  saved({ file_id: "bank-2", file_name: "ravi.xlsx", owner: "Ravi" }),
  saved({ kind: "insurance", file_id: "policy-1", file_name: "asha-policy.pdf", source: "Policy papers", owner: "", period_from: null, period_to: null }),
  saved({ kind: "tax", file_id: "tax-1", file_name: "26as.pdf", source: "Form 26AS" }),
];
const checked = (more: object) => ({
  ...saved({}), status: "verified", why: "", original_kept: true, rows_in_file: 3, rows_saved: 3, differences: [], explained: [], notes: [], ...more,
});
const NOT_CHECKED = { checked_at: null, changed_since: false, keeps_originals: true, files: [], saved: SAVED, typed_by_hand: [] };
const CHECKED = {
  ...NOT_CHECKED,
  checked_at: "2026-12-20T00:00:00+00:00", changed_since: true,
  files: [
    checked({}),
    checked({
      file_id: "bank-2", file_name: "ravi.xlsx", owner: "Ravi", status: "differs",
      differences: [{
        text: "This row isn't the same in the file and in the database.", row: 8,
        values: [
          { field: "Money out", file: "700", database: "750", show: "money" },
          { field: "Narration", file: "UPI-KIRAN", database: "UPI-MOHAN", show: "private" },
        ],
      }],
    }),
    checked({ kind: "ledger", file_id: "import-2", file_name: "trades-2.csv", imported_at: IMPORTS[1].imported_at }),
  ],
  typed_by_hand: [{ day: "2025-06-01", owner: "Asha", text: "Buy: Sample Fund", amount: "900" }],
};

/** Answers what is there now; a check changes it. */
function serve(first: object, after: object = first) {
  let now = first;
  const mock = vi.fn((url: RequestInfo | URL, _init?: RequestInit) => {
    if (String(url).endsWith("/verify")) now = after;
    return Promise.resolve(new Response(JSON.stringify(now)));
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

type Props = Partial<React.ComponentProps<typeof ImportedFiles>>;
const Page: React.FC<{ state?: Partial<InboxImportState>; more?: Props }> = ({ state, more }) => {
  const [undoResult, setUndoResult] = useState<UndoResult | null>(null);
  const s = { batchItems: [], startReread: vi.fn(), undoResult, setUndoResult, ...state } as unknown as InboxImportState;
  return (
    <ImportedFiles
      s={s} imports={IMPORTS} privacy={false} onEditsLostByReverse={async () => []} onReverseImport={vi.fn()} onShowImport={vi.fn()} {...more}
    />
  );
};
const show = async (more: Props = {}, state: Partial<InboxImportState> = {}) => {
  const view = render(<Page more={more} state={state} />);
  await screen.findByRole("table", { name: "Files" });
  return view;
};
/** The line of a file, by its name. */
const line = (name: string) => screen.getByRole("button", { name: new RegExp(`^${name}`) }).closest<HTMLElement>("[role=rowgroup]")!;
const names = () => screen.getAllByRole("rowheader").map((r) => r.querySelector(".font-semibold")?.textContent);
const press = (within_: HTMLElement, name: string) => fireEvent.click(within(within_).getByRole("button", { name }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ImportedFiles", () => {
  it("lists every file before any check, then what needs a person first", async () => {
    const mock = serve(NOT_CHECKED, CHECKED);
    await show();
    expect(screen.getByText("6 files")).toBeTruthy();
    expect(line("asha.xlsx").textContent).toContain("Not checked yet");
    fireEvent.click(screen.getByRole("button", { name: "Check all files" }));
    expect(await screen.findByText("1 of 5 files verified")).toBeTruthy();
    expect(mock.mock.calls.filter(([u]) => String(u).endsWith("/verify"))).toHaveLength(1);
    // Differs, not checked, not re-checked, verified, undone.
    expect(names()).toEqual(["ravi.xlsx", "trades-1.csv", "26as.pdf", "asha-policy.pdf", "asha.xlsx", "trades-2.csv"]);
    expect(line("trades-2.csv").textContent).toContain("Undone");
    expect(screen.getByText(/Your data has changed since this check/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^Typed by hand/ }));
    expect(screen.getByText("Buy: Sample Fund")).toBeTruthy();
  });

  it("shows a file's differences, the rows it left out and why something is unknown", async () => {
    serve(CHECKED);
    await show();
    fireEvent.click(screen.getByRole("button", { name: /^ravi\.xlsx.*1 difference/ }));
    expect(screen.getByText("Row 8:")).toBeTruthy();
    expect(screen.getByText("UPI-MOHAN")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^trades-1\.csv.*2 rows not added/ }));
    const left = screen.getByRole("list", { name: "Rows not added from trades-1.csv" });
    expect(left.textContent).toContain("$123.45");
    fireEvent.click(screen.getByRole("button", { name: /^asha-policy/ }));
    expect(screen.getByText(/The person isn't known/)).toBeTruthy();
    expect(document.body.textContent).not.toContain("ABCDE1234F");
  });

  it("hides amounts, the bank's words, account digits and a policy's name in privacy mode", async () => {
    serve(CHECKED);
    const { container } = await show({ privacy: true });
    for (const row of screen.getAllByRole("rowheader")) fireEvent.click(within(row).getByRole("button"));
    expect(container.textContent).toContain("$••••");
    expect(container.textContent).not.toMatch(/UPI-|₹\d|\$\d|1111|asha-policy/);
  });

  it("narrows by name, status and the person in the sidebar", async () => {
    serve(CHECKED);
    const { unmount } = await show();
    fireEvent.change(screen.getByLabelText("Search by file name"), { target: { value: "TRADES" } });
    expect(names()).toEqual(["trades-1.csv", "trades-2.csv"]);
    fireEvent.click(screen.getByRole("button", { name: /^Undone 1/ }));
    expect(names()).toEqual(["trades-2.csv"]);
    unmount();
    await show({ ownerLabel: "Ravi" });
    expect(names()).toEqual(["ravi.xlsx"]);
    expect(screen.getByText(/1 file doesn't say whose it is/)).toBeTruthy();
  });

  it("shows 15 files at a time", async () => {
    serve({ ...NOT_CHECKED, saved: Array.from({ length: 40 }, (_, i) => saved({ file_id: `bank-${i + 1}`, file_name: `f${i}.xlsx` })) });
    await show({ imports: [] });
    expect(names()).toHaveLength(15);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("16 to 30 of 40")).toBeTruthy();
  });

  it("offers undo and reading again only where they work", async () => {
    serve(CHECKED);
    await show();
    const has = (name: string) => within(line(name)).queryAllByRole("button").map((b) => b.getAttribute("aria-label")).filter(Boolean);
    expect(has("trades-1.csv")).toEqual(["Undo this import", "Read this file again", "View original"]);
    expect(has("trades-2.csv")).toEqual(["Read this file again", "View original"]);
    expect(has("asha.xlsx")).toEqual(["View original"]);
  });

  it("names the hand edits an undo would lose before it can be confirmed, then says what it did", async () => {
    serve(CHECKED);
    const lost: LostEditDetail[] = [{ kind: "edit", instrument: "Sample", account: "Demo", message: "Your edit of ₹50,000.00 would be lost." }];
    const decided = {
      import_file_id: 1, filename: "trades-1.csv", instrument: "Demo PPF", kind: "replaced",
      what_was_done: "Demo PPF: ₹1,00,000.00 replaced another.", if_wrong: "Import it again.",
    };
    const onReverseImport = vi.fn(async () => ({ reversed_events: 3, restored_events: 1, decisions: [decided] }));
    await show({ onEditsLostByReverse: async () => lost, onReverseImport, privacy: true });
    press(line("trades-1.csv"), "Undo this import");
    expect((await screen.findByRole("alert")).textContent).toContain("Your edit of ₹•••• would be lost.");
    press(line("trades-1.csv"), "Cancel");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(onReverseImport).not.toHaveBeenCalled();
    press(line("trades-1.csv"), "Undo this import");
    fireEvent.click(await screen.findByRole("button", { name: "Undo import" }));
    const done = (await screen.findByText(/3 events reversed, 1 event restored/)).closest("[role=status]")!;
    expect(onReverseImport).toHaveBeenCalledWith(1);
    expect(done.textContent).toContain("₹•••• replaced another");
    expect(document.activeElement).toBe(done);
  });

  it("does not offer to confirm an undo that would be refused", async () => {
    serve(CHECKED);
    await show({ onEditsLostByReverse: () => Promise.reject(new Error("Undo the later import first.")) });
    press(line("trades-1.csv"), "Undo this import");
    expect(await within(line("trades-1.csv")).findByText("Undo the later import first.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Undo import" })).toBeNull();
  });

  it("asks before replacing files under review, and for a locked PDF's password", async () => {
    serve(CHECKED);
    const startReread = vi.fn().mockRejectedValueOnce(new ApiError(400, "Missing PDF password.", "Missing PDF password.", null)).mockResolvedValueOnce({});
    const onShowImport = vi.fn();
    const waiting = { id: "x", preview: null, commitResult: null } as unknown as InboxImportState["batchItems"][number];
    await show({ onShowImport }, { startReread, batchItems: [waiting] });
    press(line("trades-1.csv"), "Read this file again");
    expect(startReread).not.toHaveBeenCalled();
    press(line("trades-1.csv"), "Replace them");
    fireEvent.change(await screen.findByLabelText("PDF password for trades-1.csv"), { target: { value: "made-up" } });
    expect(onShowImport).not.toHaveBeenCalled();
    await act(async () => press(line("trades-1.csv"), "Read with password"));
    expect(startReread.mock.calls).toEqual([[1, undefined], [1, "made-up"]]);
    await waitFor(() => expect(onShowImport).toHaveBeenCalledOnce());
  });

  it("keeps the imports in reach when the check can't be loaded", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "No." }), { status: 500 })));
    await show();
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(names()).toEqual(["trades-1.csv", "trades-2.csv"]);
  });
});

it("knows where the parts of other pages have moved to", () => {
  expect(movedTab("inbox", "history", null)).toBe("files");
  expect(movedTab("inbox", "upload", null)).toBe("import");
  expect(movedTab("inbox", "alerts", null)).toBeNull();
  expect(movedTab("reconcile", null, "files")).toBe("files");
  expect(movedTab("reconcile", null, "units")).toBeNull();
  expect([filesTabIn("files"), filesTabIn("nonsense"), filesTabIn(null)]).toEqual(["files", "import", "import"]);
});
