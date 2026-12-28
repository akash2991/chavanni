import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { TaxPage } from "../../pages/TaxPage";
import { AnnouncedDividends } from "./AnnouncedDividends";

type Announced = components["schemas"]["AnnouncedDividendsResponse"];
type Row = components["schemas"]["AnnouncedDividendDto"];

const PANS = [
  { pan_id: "p1", pan: "ABCDE1234F", label: "Asha Example", is_primary: true },
  { pan_id: "p2", pan: "FGHIJ5678K", label: "Ravi Example", is_primary: false },
];

let nextId = 1;
function row(name: string, changed: Partial<Row> = {}): Row {
  const id = nextId++;
  return {
    announcement_id: id,
    account_id: 10,
    account_label: "Example Broker · 001",
    pan_id: "p1",
    instrument_id: id,
    instrument_name: name,
    symbol: name.toUpperCase(),
    ex_date: "2025-08-14",
    record_date: "2025-08-14",
    raw_purpose: "INTDIV - RS 12.50 PER SH",
    units: "100",
    amount_per_share: "12.5",
    gross_amount: "1250.00",
    unknown_reason: null,
    may_need_approval: false,
    status: "not_recorded",
    dismissed: false,
    matches: [],
    ...changed,
  };
}

const possibly = (name: string, eventId = 77) =>
  row(name, {
    status: "possibly_recorded",
    matches: [{ event_id: eventId, received_on: "2025-09-02", amount: "1249.00", account_id: 10 }],
  });

let answer: Announced;
let posts: { url: string; body: Record<string, unknown> }[];
let reads: string[];
let onPost: () => Response | Promise<Response>;

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  nextId = 1;
  posts = [];
  reads = [];
  onPost = () => json({ event_ids: [1] });
  answer = {
    coverage: { starts_on: "2025-08-01", last_file_on: "2025-12-24", gaps: [] },
    rows: [],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        posts.push({ url, body: JSON.parse(String(init.body)) });
        return onPost();
      }
      reads.push(url);
      return json(answer);
    })
  );
});

afterEach(() => vi.unstubAllGlobals());

async function show(rows: Row[], { privacy = false, panId = "p1" } = {}) {
  answer.rows = rows;
  const onSaved = vi.fn().mockResolvedValue(undefined);
  const props = { pans: PANS, panId, refreshKey: 1, onSaved };
  const view = render(<AnnouncedDividends {...props} privacy={privacy} />);
  await waitFor(() => expect(screen.queryByText("Loading announced dividends…")).toBeNull());
  return {
    onSaved,
    refresh: (refreshKey: number) =>
      view.rerender(<AnnouncedDividends {...props} privacy={privacy} refreshKey={refreshKey} />),
  };
}

// The phone cards are also in the document, hidden by CSS that jsdom doesn't have.
const table = () => within(screen.getByRole("table"));
const dateOf = (name: string) =>
  table().getByLabelText<HTMLInputElement>(new RegExp(`^Date received: ${name}`));
const grossOf = (name: string) =>
  table().getByLabelText<HTMLInputElement>(new RegExp(`^Gross amount in rupees: ${name}`));
const enterDate = (name: string, value: string) =>
  fireEvent.change(dateOf(name), { target: { value } });
const addButton = () => screen.getByRole<HTMLButtonElement>("button", { name: /^Add/ });

describe("AnnouncedDividends list", () => {
  it("shows the figures, leaves the date blank and fills in the gross amount", async () => {
    await show([row("Alpha")]);
    const text = screen.getByRole("table").textContent;
    expect(text).toContain("INTDIV - RS 12.50 PER SH");
    expect(text).toContain("Ex-date 14 Aug 2025");
    expect(text).toContain("₹12.50");
    expect(text).toContain("Not recorded");
    expect(dateOf("Alpha").value).toBe("");
    expect(grossOf("Alpha").value).toBe("1250.00");
    expect(addButton().disabled).toBe(true);
    expect(screen.getByText(/isn't limited to the chosen financial year.*before TDS/)).toBeTruthy();
    expect(reads).toEqual(["/api/dividend-announcements?pan_id=p1"]);
  });

  it("hides recorded and dismissed rows until asked, with their counts", async () => {
    await show([
      row("Alpha"),
      row("Beta", {
        status: "recorded",
        matches: [{ event_id: 5, received_on: "2025-09-01", amount: "1300.00", account_id: 10 }],
      }),
      row("Gamma", { dismissed: true }),
    ]);
    expect(table().queryByText("Beta")).toBeNull();
    expect(table().queryByText("Gamma")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Show recorded (1)" }));
    expect(table().getByText("Beta")).toBeTruthy();
    expect(table().getByText("₹1,300.00")).toBeTruthy();
    expect(table().queryByLabelText(/Date received: Beta/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Show dismissed (1)" }));
    expect(table().getByRole("button", { name: /^Bring back: Gamma/ })).toBeTruthy();
  });

  it("shows a dash and the reason for unknown units, and takes a typed amount", async () => {
    await show([
      row("Alpha", {
        units: null,
        gross_amount: null,
        unknown_reason: "The units held before the first statement aren't known.",
      }),
    ]);
    expect(table().getByText("The units held before the first statement aren't known.")).toBeTruthy();
    expect(table().getByText("—")).toBeTruthy();
    enterDate("Alpha", "2025-09-01");
    expect(table().getByText(/Enter a gross amount above zero/)).toBeTruthy();
    expect(addButton().disabled).toBe(true);
    await userEvent.type(grossOf("Alpha"), "1,200.50");
    await userEvent.click(addButton());
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body.rows).toMatchObject([{ gross_amount: "1200.50" }]);
  });

  it("says once that a final dividend may need approval, and marks the rows", async () => {
    await show([
      row("Alpha", { may_need_approval: true }),
      row("Beta", { may_need_approval: true }),
      row("Gamma"),
    ]);
    expect(screen.getAllByText(/may still need shareholder approval/)).toHaveLength(1);
    expect(table().getAllByText("May need shareholder approval")).toHaveLength(2);
  });

  it("shows where coverage starts and names the gaps", async () => {
    answer.coverage.gaps = [{ after: "2025-09-05", before: "2025-09-20" }];
    await show([]);
    expect(screen.getByText(/daily files from 1 Aug 2025 to 24 Dec 2025/)).toBeTruthy();
    expect(screen.getByText(/between 5 Sep 2025 and 20 Sep 2025/)).toBeTruthy();
    expect(screen.getByText(/No dividends have been announced/)).toBeTruthy();
  });

  it("explains what will appear when no file has been read", async () => {
    answer.coverage = { starts_on: null, last_file_on: null, gaps: [] };
    await show([]);
    expect(screen.getByText(/No NSE files have been read for dividends yet/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open Sync & Backups" })).toBeTruthy();
  });

  it("names the person only when the whole family is shown", async () => {
    await show([row("Alpha", { pan_id: "p2" })], { panId: "" });
    expect(reads).toEqual(["/api/dividend-announcements"]);
    expect(table().getByText("Ravi Example")).toBeTruthy();
  });

  it("masks every rupee amount in privacy mode, and can still add a known one", async () => {
    await show([row("Alpha"), possibly("Beta"), row("Gamma", { gross_amount: null })], {
      privacy: true,
    });
    const text = document.body.textContent ?? "";
    for (const amount of ["12.5", "1250", "1,250", "1249", "1,249"]) expect(text).not.toContain(amount);
    expect(screen.queryByLabelText(/Gross amount in rupees/)).toBeNull();
    enterDate("Gamma", "2025-09-01");
    expect(table().getByText("Turn off privacy mode to enter the gross amount.")).toBeTruthy();
    enterDate("Gamma", "");
    enterDate("Alpha", "2025-09-01");
    await userEvent.click(addButton());
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body.rows).toMatchObject([{ announcement_id: 1, gross_amount: "1250.00" }]);
  });

  it("keeps the last list, with a note, when a refresh fails", async () => {
    const { refresh } = await show([row("Alpha")]);
    vi.mocked(fetch).mockRejectedValueOnce(new TypeError("offline"));
    refresh(2);
    expect(await screen.findByText("This list may be out of date")).toBeTruthy();
    expect(table().getByText("Alpha")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText("This list may be out of date")).toBeNull());
  });
});

describe("AnnouncedDividends adding", () => {
  it("adds only the rows with a date, then reads the list and the income again", async () => {
    const { onSaved } = await show([row("Alpha"), row("Beta"), row("Gamma")]);
    enterDate("Alpha", "2025-09-01");
    enterDate("Gamma", "2025-09-03");
    expect(addButton().textContent).toBe("Add 2 dividends");
    answer.rows = answer.rows.slice(1, 2);
    await userEvent.click(addButton());
    expect(await screen.findByText(/^Added 2 dividends\. Chavanni counts them in the financial year you received them/)).toBeTruthy();
    expect(posts).toHaveLength(1);
    expect(posts[0].url).toBe("/api/dividend-announcements/record");
    expect(posts[0].body.rows).toEqual([
      { announcement_id: 1, account_id: 10, instrument_id: 1, received_on: "2025-09-01", gross_amount: "1250.00", confirmed_event_ids: [] },
      { announcement_id: 3, account_id: 10, instrument_id: 3, received_on: "2025-09-03", gross_amount: "1250.00", confirmed_event_ids: [] },
    ]);
    expect(onSaved).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(table().queryByText("Alpha")).toBeNull());
    expect(document.activeElement?.textContent).toBe("Dividends announced on shares you held");
  });

  it("says why beside a row that isn't complete, and lets it be cleared", async () => {
    await show([row("Alpha"), row("Beta")]);
    enterDate("Alpha", "2025-09-01");
    enterDate("Beta", "2025-08-13");
    const reason = table().getByText("The date received can't be before the ex-date, 14 Aug 2025.");
    expect(dateOf("Beta").getAttribute("aria-describedby")).toBe(reason.id);
    expect(reason.id).not.toContain(" ");
    expect(dateOf("Beta").getAttribute("aria-invalid")).toBe("true");
    expect(addButton().disabled).toBe(true);

    enterDate("Beta", "2999-01-01");
    expect(table().getByText("The date received can't be after today.")).toBeTruthy();

    enterDate("Beta", "");
    await userEvent.type(grossOf("Beta"), "9");
    expect(table().getByText("Enter the date received, or clear this row.")).toBeTruthy();
    await userEvent.click(table().getByRole("button", { name: /^Clear what you entered: Beta/ }));
    expect(grossOf("Beta").value).toBe("1250.00");
    expect(document.activeElement).toBe(dateOf("Beta"));
    expect(addButton().disabled).toBe(false);
    expect(addButton().textContent).toBe("Add 1 dividend");
  });

  it.each(["0", "0.00", "-5", "abc", "1.234", ""])("refuses the gross amount %j", async (typed) => {
    await show([row("Alpha")]);
    enterDate("Alpha", "2025-09-01");
    fireEvent.change(grossOf("Alpha"), { target: { value: typed } });
    expect(table().getByText(/Enter a gross amount above zero/)).toBeTruthy();
    expect(addButton().disabled).toBe(true);
  });

  it("needs a tick for a possibly recorded row, and again if the possible match changes", async () => {
    const { refresh } = await show([possibly("Alpha")]);
    expect(table().getByText("₹1,249.00")).toBeTruthy();
    expect(table().getByText(/^2 Sep 2025/)).toBeTruthy();
    enterDate("Alpha", "2025-09-05");
    expect(table().getByText("Tick this to add it, or clear this row.")).toBeTruthy();
    expect(addButton().disabled).toBe(true);
    const tick = () => table().getByRole("checkbox", { name: /This is a different dividend.*Alpha/ });
    await userEvent.click(tick());
    expect(addButton().disabled).toBe(false);

    nextId = 1;
    answer.rows = [possibly("Alpha", 78)];
    refresh(2);
    await waitFor(() => expect(addButton().disabled).toBe(true));
    expect(dateOf("Alpha").value).toBe("2025-09-05");
    await userEvent.click(tick());
    await userEvent.click(addButton());
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body.rows).toMatchObject([{ confirmed_event_ids: [78] }]);
  });

  it("retries a lost answer with the same key, and uses a new key for changed rows", async () => {
    await show([row("Alpha")]);
    enterDate("Alpha", "2025-09-01");
    onPost = () => Promise.reject(new TypeError("offline"));
    await userEvent.click(addButton());
    expect(await screen.findByText(/may already be saved; pressing Add again is safe/)).toBeTruthy();
    await userEvent.click(addButton());
    await waitFor(() => expect(posts).toHaveLength(2));
    await screen.findByText(/pressing Add again is safe/);
    enterDate("Alpha", "2025-09-02");
    onPost = () => json({ event_ids: [1] });
    await userEvent.click(addButton());
    await screen.findByText(/^Added 1 dividend\./);
    const keys = posts.map((p) => p.body.save_key);
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
  });

  it.each([409, 404])("on a %i shows the server's words, keeps the typing and reads again", async (status) => {
    const { onSaved } = await show([row("Alpha"), row("Beta")]);
    enterDate("Alpha", "2025-09-01");
    enterDate("Beta", "2025-09-02");
    onPost = () => json({ detail: "Beta (ex-date 2025-08-14): already recorded." }, status);
    answer.rows = answer.rows.map((r) =>
      r.instrument_name === "Beta" ? { ...r, status: "recorded" as const } : r
    );
    await userEvent.click(addButton());
    expect(await screen.findByText("Beta (ex-date 2025-08-14): already recorded.")).toBeTruthy();
    await waitFor(() => expect(table().queryByText("Beta")).toBeNull());
    expect(dateOf("Alpha").value).toBe("2025-09-01");
    expect(addButton().textContent).toBe("Add 1 dividend");
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("clears what was typed for a row when a refresh gives it another share", async () => {
    const { refresh } = await show([row("Alpha", { symbol: "SAME" }), row("Gamma")]);
    enterDate("Alpha", "2025-09-01");
    enterDate("Gamma", "2025-09-03");
    answer.rows = [
      { ...answer.rows[0], instrument_id: 99, instrument_name: "Beta" },
      answer.rows[1],
    ];
    refresh(2);
    await waitFor(() => expect(table().getByText("Beta")).toBeTruthy());
    expect(dateOf("Beta").value).toBe("");
    expect(dateOf("Gamma").value).toBe("2025-09-03");
    expect(addButton().textContent).toBe("Add 1 dividend");
  });

  it("keeps both rows filled in when the server asks to add one of them first", async () => {
    await show([row("Alpha"), row("Alpha", { account_id: 11, account_label: "Example Demat · 002" })]);
    const dates = () => table().getAllByLabelText<HTMLInputElement>(/^Date received: Alpha/);
    for (const input of dates()) fireEvent.change(input, { target: { value: "2025-09-01" } });
    onPost = () => json({ detail: "These may be the same payment. Add one of them first." }, 409);
    await userEvent.click(addButton());
    expect((await screen.findByRole("alert")).textContent).toContain("Add one of them first.");
    await waitFor(() => expect(reads).toHaveLength(2));
    expect(dates().map((input) => input.value)).toEqual(["2025-09-01", "2025-09-01"]);
  });

  it("starts a new save after a used key is refused, with words that suit the list", async () => {
    await show([row("Alpha")]);
    enterDate("Alpha", "2025-09-01");
    onPost = () => Promise.reject(new TypeError("offline"));
    await userEvent.click(addButton());
    await screen.findByText(/pressing Add again is safe/);
    onPost = () =>
      json(
        {
          detail:
            "That entry was already changed or deleted, so nothing was added again. " +
            "Close this form and add it again if you still need it.",
        },
        409
      );
    await userEvent.click(addButton());
    expect(
      await screen.findByText(/nothing was added again\. Check the list, then press Add again if you/)
    ).toBeTruthy();
    expect(dateOf("Alpha").value).toBe("2025-09-01");
    onPost = () => json({ event_ids: [1] });
    await waitFor(() => expect(addButton().getAttribute("aria-busy")).toBeNull());
    await userEvent.click(addButton());
    await screen.findByText(/^Added 1 dividend\./);
    const keys = posts.map((p) => p.body.save_key);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
  });

  it("dismisses a row and brings it back", async () => {
    await show([row("Alpha"), row("Beta")]);
    onPost = () => new Response(null, { status: 204 });
    answer.rows = answer.rows.map((r, i) => ({ ...r, dismissed: i === 0 }));
    await userEvent.click(table().getByRole("button", { name: /^Dismiss: Alpha/ }));
    await waitFor(() => expect(table().queryByText("Alpha")).toBeNull());
    expect(posts[0]).toEqual({
      url: "/api/dividend-announcements/dismiss",
      body: { announcement_id: 1, account_id: 10 },
    });
    await userEvent.click(screen.getByRole("button", { name: "Show dismissed (1)" }));
    answer.rows = answer.rows.map((r) => ({ ...r, dismissed: false }));
    await userEvent.click(table().getByRole("button", { name: /^Bring back: Alpha/ }));
    await waitFor(() => expect(dateOf("Alpha")).toBeTruthy());
    expect(posts[1].url).toBe("/api/dividend-announcements/restore");
  });
});

describe("AnnouncedDividends on the tax page", () => {
  const page = (panId: string, income: components["schemas"]["IncomeResponse"] | null) => (
    <TaxPage
      pans={PANS}
      selectedPan={panId}
      onSelectPan={vi.fn()}
      availableFys={["2025-26"]}
      selectedFy="2025-26"
      onSelectFy={vi.fn()}
      gains={null}
      harvest={null}
      income={income}
      taxLabels={null}
      privacy={false}
      themeKey="light"
      onEditEvent={vi.fn()}
      onOpenTaxClass={vi.fn()}
      onSaveResidency={vi.fn()}
      onPricesSaved={vi.fn()}
    />
  );
  const list = () =>
    within(screen.getByRole("region", { name: "Dividends announced on shares you held" }));
  const date = () => list().getAllByLabelText<HTMLInputElement>(/^Date received: Alpha/)[0];

  it("is there without income, keeps typing when income loads, and clears it for a new PAN", async () => {
    answer.rows = [row("Alpha")];
    const view = render(page("p1", null));
    await userEvent.click(screen.getByRole("tab", { name: /Dividends & Interest/ }));
    await waitFor(() => expect(date()).toBeTruthy());
    fireEvent.change(date(), { target: { value: "2025-09-01" } });

    const income = {
      fy: "2025-26",
      events: [],
      by_instrument: [],
      monthly_series: [],
      rule_notes: [],
      dividend_quarters: [],
      quality: { state: "exact", label: "Exact", reasons: [] },
    } as unknown as components["schemas"]["IncomeResponse"];
    await act(async () => view.rerender(page("p1", income)));
    expect(screen.getByText("No dividends or interest yet")).toBeTruthy();
    expect(date().value).toBe("2025-09-01");

    await act(async () => view.rerender(page("p2", income)));
    await waitFor(() => expect(date().value).toBe(""));
    expect(reads.at(-1)).toBe("/api/dividend-announcements?pan_id=p2");
  });
});
