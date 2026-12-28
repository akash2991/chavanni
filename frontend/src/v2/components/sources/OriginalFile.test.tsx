import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { QualityUiContext } from "../../../components/common/QualityBadge";
import { OriginalFileButton } from "./OriginalFile";
import { columnName } from "./SheetView";

const HOSTILE = '<img src=x onerror=alert(1)> =HYPERLINK("https://example.test")';
const INFO = { file_name: "made-up.xlsx", format: "sheet", size_bytes: 10, problem: "" };
const ROWS = {
  sheets: ["First", "Second"], sheet: "First", start: 1, row_count: 400, column_count: 2, heading_row: 1,
  heading: ["Name", "Amount"], rows: [["Name", "Amount"], [HOSTILE, "1,50,000"], ["Sample", null]], found: [3],
  has_macros: false,
};

function serve(answers: Record<string, object>) {
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn((url: RequestInfo | URL, init?: RequestInit) => {
    const path = String(url).replace("/api/originals/", "");
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {};
    calls.push({ path, body });
    return Promise.resolve(new Response(JSON.stringify(answers[path.split("/")[1] ?? ""])));
  }));
  return calls;
}
const open = (props: { fileId: string; row?: number }, privacy = false) => {
  render(
    <QualityUiContext.Provider value={{ privacy }}>
      <OriginalFileButton {...props} />
    </QualityUiContext.Provider>,
  );
  fireEvent.click(screen.getByRole("button", { name: /original/ }));
};

beforeAll(async () => {
  // The first load of the viewer's own chunk is slow in tests.
  await import("./OriginalViewer");
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("OriginalFileButton", () => {
  it("shows cells as text and marks the row asked for", async () => {
    const calls = serve({ "": INFO, rows: ROWS });
    open({ fileId: "bank-5", row: 3 });
    const table = await screen.findByRole("table");
    expect(within(table).getByText(HOSTILE)).toBeTruthy();
    expect(table.querySelector("img, a, script")).toBeNull();
    expect(table.querySelector("[aria-current=true]")?.textContent).toContain("Sample");
    expect(calls[1]).toEqual({ path: "bank-5/rows", body: { row: 3 } });
    fireEvent.click(screen.getByRole("tab", { name: "Second" }));
    await waitFor(() => expect(calls.at(-1)?.body).toEqual({ sheet: "Second", start: 1 }));
  });

  it("searches in the body and goes to the page with the match", async () => {
    const calls = serve({ "": INFO, rows: ROWS, find: { rows: [2, 390], total: 2 } });
    open({ fileId: "import-1" });
    fireEvent.change(await screen.findByLabelText("Search in this sheet"), { target: { value: "150000" } });
    fireEvent.click(screen.getByRole("button", { name: "Find" }));
    await screen.findByText("1 of 2 rows");
    expect(calls.every((c) => !c.path.includes("150000"))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Next match" }));
    await waitFor(() => expect(calls.at(-1)?.body).toEqual({ sheet: "First", start: 390 }));
  });

  it("asks for nothing in the file until told to, in privacy mode", async () => {
    const calls = serve({ "": INFO, rows: ROWS });
    open({ fileId: "import-1" }, true);
    const show = await screen.findByRole("button", { name: "Show anyway" });
    expect(calls.map((c) => c.path)).toEqual(["import-1"]);
    fireEvent.click(show);
    await screen.findByRole("table");
  });

  it("says what is wrong when there is no original", async () => {
    serve({ "": { file_name: "a.xlsx", format: null, size_bytes: null, problem: "No copy of this file is kept." } });
    open({ fileId: "import-1" });
    await screen.findByText("No copy of this file is kept.");
    expect(screen.queryByRole("button", { name: "Download original" })).toBeNull();
  });

  it("asks for a PDF's password and sends it only with that file's pages", async () => {
    const calls = serve({
      "": { ...INFO, file_name: "a.pdf", format: "pdf" }, page: { needs_password: true, page: null, pages: null, png_base64: null, found: [] },
    });
    open({ fileId: "event-1" });
    fireEvent.change(await screen.findByLabelText("PDF password"), { target: { value: "made-up" } });
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    await screen.findByText(/didn't open the file/);
    expect(calls.at(-1)).toEqual({ path: "event-1/page", body: { password: "made-up" } });
  });
});

it("names columns as Excel does", () => {
  expect([0, 25, 26, 701, 702].map(columnName)).toEqual(["A", "Z", "AA", "ZZ", "AAA"]);
});
