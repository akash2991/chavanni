// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { forgetAnswers } from "../lib/answers";
import { forgetTodo } from "../lib/todoStore";
import { PlanBlock } from "../components/planning/PlanBlock";
import { TodoPage } from "./TodoPage";

const TEXT = `## Recommendations
| Key | Level | Do | Who | By | Why | Page |
| --- | --- | --- | --- | --- | --- | --- |
| policy | Could | Read the policy | Asha | 2027-06-01 | | insurance |
| gst | Must | Get a GST number | Asha | 2027-01-12 | Invoices above ₹20,00,000 need one | tax |
| receipts | Should | Send the rent receipts | Asha and Ravi | 2027-01-02 | | tax |
| bangles | | Weigh the bangles | Ravi | | | metals |
| [x] account | Must | Open the account | Asha | 2027-01-01 | | |

## Tax
### Old or new regime?
Status: Needs Ravi
**Depends on the rent.**

Next: Find the receipts

### Is the rent claimed?
Page: tax
Status: Answered
`;
type Row = components["schemas"]["TodoRow"];
let rows: Row[];
let puts: { key: string; body: Record<string, unknown> }[];
let refuse = false;
const item = (key: string, text: string, over: object = {}) => ({
  key, text, detail: null, amount: null, link_label: "See them", link_path: `/${key}`, note_key: null, ...over,
});
const app = {
  data: {
    risk_notes: [{ note_key: "big", title: "One big holding", body: "It is worth ₹5,000.", severity: "info", link_path: "/overlap", link_label: "Look" }],
  } as unknown as components["schemas"]["OverviewResponse"],
  attention: {
    data: { items: [item("bank", "4 things don't match"), item("reconcile:1", "1 mismatch", { note_key: "reconcile:1", amount: "5000.00" })], undated_deposits: 1 },
    failed: null, retry: vi.fn(),
  },
  onOpenPath: vi.fn(), onNavigate: vi.fn(), onDismissNote: vi.fn(),
};

beforeEach(() => {
  rows = [];
  puts = [];
  refuse = false;
  localStorage.clear();
  forgetTodo();
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (url.startsWith("/api/planning")) return json({ text: TEXT, today: "2027-01-10" });
    if (url.startsWith("/api/meta")) return json({ pending_review_count: 2, other_alert_count: 0 });
    if (init?.method === "PUT") {
      if (refuse) return json({ detail: "The disk is full." }, 500);
      const key = decodeURIComponent(url.slice("/api/todo/".length));
      const body = JSON.parse(String(init.body));
      puts.push({ key, body });
      rows = rows.filter((r) => r.key !== key);
      if (body.state !== "open" || body.pinned) rows.push({ key, ...body });
      return json({ key, ...body });
    }
    return json({ today: "2027-01-10", rows });
  }));
});
afterEach(() => {
  cleanup();
  forgetAnswers();
  vi.unstubAllGlobals();
});

const groups = () =>
  screen.getAllByRole("region").filter((r) => r.querySelector("h2.cv-eyebrow") && within(r).queryAllByRole("button", { name: /^Done: / }).length)
    .map((r) => [r.querySelector("h2")!.textContent, within(r).getAllByRole("listitem").map((li) => li.querySelector("button")!.textContent)]);
const rowOf = (what: string) => screen.getByRole("button", { name: `Done: ${what}` }).closest("li")!;
const open = async (privacy = false) => {
  render(<TodoPage {...app} privacy={privacy} />);
  await screen.findByRole("button", { name: "Done: Get a GST number" });
};

it("lists what to do in groups, the most pressing on top, one line each", async () => {
  await open();
  expect(groups()).toEqual([
    ["Now · 2", ["2d2 days left.Must: Get a GST number", "8d lateOverdue by 8 days.Send the rent receipts"]],
    ["Later · 1", ["142d142 days left.Read the policy"]],
    ["No date · 2", ["—No date.Weigh the bangles", "—No date.Old or new regime?"]],
  ]);
  const row = rowOf("Get a GST number");
  expect(within(row).getByText("Asha").textContent).toBe("Who: Asha");
  expect(within(row).getByRole("link", { name: "Tax →" }).getAttribute("href")).toBe("#tax");
  // Neither the key nor the why is on the row, which opens on a click.
  expect(row.textContent).not.toMatch(/gst|Invoices/);
  fireEvent.click(row.querySelector("button")!);
  expect(within(row).getByText("Invoices above ₹20,00,000 need one")).toBeTruthy();
  expect(within(row).getByText("Must")).toBeTruthy();
  expect(within(row).getByText("By 12 Jan")).toBeTruthy();
  const asked = rowOf("Old or new regime?");
  expect(within(asked).getByRole("link", { name: "Answers →" }).getAttribute("href")).toBe("#planning");
  fireEvent.click(asked.querySelector("button")!);
  expect(within(asked).getByText("Depends on the rent.")).toBeTruthy();
});

it("marks a row done, undoes it at once, and brings one back from the bottom", async () => {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Done: Get a GST number" }));
  expect(screen.queryByRole("button", { name: "Done: Get a GST number" })).toBeNull();
  expect(groups()[0][0]).toBe("Now · 1");
  expect(screen.getByRole("status").textContent).toContain("Done: Get a GST number");
  await waitFor(() => expect(puts).toEqual([{ key: "step:gst", body: { state: "done", until: null, pinned: false } }]));
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(screen.getByRole("button", { name: "Done: Get a GST number" })).toBeTruthy();
  await waitFor(() => expect(puts[1]).toEqual({ key: "step:gst", body: { state: "open", until: null, pinned: false } }));

  fireEvent.click(screen.getByRole("button", { name: "Not needed: Weigh the bangles" }));
  const away = screen.getByRole("button", { name: "Done and put off (2)" });
  expect(away.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(away);
  const list = document.getElementById(away.getAttribute("aria-controls")!)!;
  expect(within(list).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "Not neededWeigh the banglesBring back", "Done in the planOpen the account",
  ]);
  fireEvent.click(within(list).getByRole("button", { name: "Bring back: Weigh the bangles" }));
  expect(screen.getByRole("button", { name: "Done: Weigh the bangles" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Done and put off (1)" })).toBeTruthy();
});

it("pins a row to the top and puts one off for a week", async () => {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Pin: Read the policy" }));
  expect(groups()[0]).toEqual(["Pinned · 1", ["142d142 days left.Read the policy"]]);
  expect(screen.getByRole("button", { name: "Unpin: Read the policy" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "Later: Send the rent receipts" }));
  fireEvent.click(await screen.findByRole("button", { name: "1 week" }));
  await waitFor(() => expect(puts[1]).toEqual({ key: "step:receipts", body: { state: "later", until: "2027-01-17", pinned: false } }));
  expect(screen.queryByRole("button", { name: "Done: Send the rent receipts" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Done and put off (2)" }));
  expect(screen.getByText("Back on 17 Jan")).toBeTruthy();
});

it("starts from what the server has, and takes back what it refuses", async () => {
  rows = [{ key: "step:gst", state: "done", until: null, pinned: false }, { key: "step:bangles", state: "open", until: null, pinned: true }];
  render(<TodoPage {...app} privacy={false} />);
  await screen.findByRole("button", { name: "Done: Send the rent receipts" });
  expect(groups().map((g) => g[0])).toEqual(["Pinned · 1", "Now · 1", "Later · 1", "No date · 1"]);
  refuse = true;
  fireEvent.click(screen.getByRole("button", { name: "Done: Read the policy" }));
  expect(await screen.findByText(/That couldn't be saved/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Done: Read the policy" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
});

it("shows one person's rows and remembers whose", async () => {
  await open();
  const whose = screen.getByRole("group", { name: "Whose" });
  expect(within(whose).getAllByRole("button").map((b) => b.textContent)).toEqual(["Everyone", "Asha", "Ravi"]);
  fireEvent.click(within(whose).getByRole("button", { name: "Ravi" }));
  expect(groups()).toEqual([
    ["Now · 1", ["8d lateOverdue by 8 days.Send the rent receipts"]],
    ["No date · 2", ["—No date.Weigh the bangles", "—No date.Old or new regime?"]],
  ]);
  expect(localStorage.getItem("chavanni_todo_person")).toBe("Ravi");
  cleanup();
  forgetTodo();
  render(<TodoPage {...app} privacy={false} />);
  await screen.findByRole("button", { name: "Done: Weigh the bangles" });
  expect(screen.queryByRole("button", { name: "Done: Get a GST number" })).toBeNull();
});

it("keeps what the app found below, with its own dismiss and snooze", async () => {
  await open(true);
  const part = screen.getByRole("region", { name: /From the app/ });
  expect(part.querySelector("h2")!.textContent).toBe("From the app · 2");
  expect(await within(part).findByText(/2 more items wait in the Inbox/)).toBeTruthy();
  fireEvent.click(within(part).getByRole("button", { name: "Dismiss: 1 mismatch" }));
  expect(app.onDismissNote).toHaveBeenLastCalledWith("reconcile:1", "dismiss");
  fireEvent.click(within(part).getAllByRole("button", { name: /See them/ })[0]);
  expect(app.onOpenPath).toHaveBeenLastCalledWith("/bank");
  expect(within(part).queryByText("One big holding")).toBeNull();
  fireEvent.click(within(part).getByRole("button", { name: "Worth knowing (1)" }));
  expect(within(part).getByText("One big holding")).toBeTruthy();
  expect(document.body.textContent).not.toMatch(/₹\s?\d/);
  expect(screen.queryByText("Due in the plan")).toBeNull();
});

it("hides a step on its own page once it is done, put off or not needed", async () => {
  rows = [{ key: "step:gst", state: "done", until: null, pinned: false }, { key: "step:receipts", state: "later", until: "2027-02-01", pinned: false }];
  render(<PlanBlock place="tax" privacy={false} />);
  expect(await screen.findByRole("button", { name: "Questions and answers (1)" })).toBeTruthy();
  expect(screen.queryByText("Get a GST number")).toBeNull();
  expect(screen.queryByText("Send the rent receipts")).toBeNull();
  cleanup();
  forgetTodo();
  rows = [];
  render(<PlanBlock place="tax" privacy={false} />);
  fireEvent.click(await screen.findByRole("button", { name: /^\d+ to do$/ }));
  expect(screen.getByText("Get a GST number")).toBeTruthy();
  expect(screen.getByRole("link", { name: "All to do →" }).getAttribute("href")).toBe("#todo");
});

it("says so without a plan, and still shows what the app found", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) =>
    new Response(JSON.stringify(url.startsWith("/api/planning") ? { text: null, today: "2027-01-10" } : { today: "2027-01-10", rows: [], pending_review_count: 0, other_alert_count: 0 }), { status: 200 })
  ));
  render(<TodoPage {...app} privacy={false} />);
  expect(await screen.findByText(/come from PLANNING.md/)).toBeTruthy();
  expect(screen.getByText("4 things don't match")).toBeTruthy();
});
