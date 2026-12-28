// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { AttentionPage, type AttentionPageProps } from "./AttentionPage";

const note = (note_key: string, title: string, link_path: string) => ({
  note_key, title, body: `${title} is worth ₹5,000.`, severity: "info", link_path, link_label: "Look",
});
const item = (key: string, text: string, over: object = {}) => ({
  key, text, detail: null, amount: null, link_label: "See them", link_path: `/${key}`, note_key: null, ...over,
});
const attention = {
  data: {
    items: [
      item("bank", "4 things don't match"),
      item("fd-1", "Sample FD matures today", { amount: "5000.00" }),
      item("reconcile:1", "1 mismatch", { note_key: "reconcile:1", detail: "Off by ₹5,000." }),
    ],
    undated_deposits: 1,
  },
  failed: null,
  retry: vi.fn(),
};
const data = {
  risk_notes: [note("reconcile:1", "1 mismatch", "/reconcile"), note("big", "One big holding", "/overlap")],
} as unknown as components["schemas"]["OverviewResponse"];
const actions = { onOpenPath: vi.fn(), onNavigate: vi.fn(), onDismissNote: vi.fn() };
const page = (over: Partial<AttentionPageProps> = {}) => (
  <AttentionPage data={data} attention={attention} privacy={false} {...actions} {...over} />
);

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ pending_review_count: 2, other_alert_count: 1 }), { status: 200 })));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("lists what to act on, then what is worth knowing, each once", async () => {
  render(page());
  expect(await screen.findByText(/3 more items wait in the Inbox/)).toBeTruthy();
  expect(screen.getAllByText("1 mismatch")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Dismiss: 1 mismatch" }));
  expect(actions.onDismissNote).toHaveBeenLastCalledWith("reconcile:1", "dismiss");
  fireEvent.click(screen.getAllByRole("button", { name: /See them/ })[0]);
  expect(actions.onOpenPath).toHaveBeenLastCalledWith("/bank");
  const known = screen.getByRole("heading", { name: "Worth knowing" }).closest("aside")!;
  expect(within(known).getByText("One big holding")).toBeTruthy();
  fireEvent.click(within(known).getByRole("button", { name: "Snooze 14d" }));
  expect(actions.onDismissNote).toHaveBeenLastCalledWith("big", "snooze");
  expect(screen.getByText(/1 fixed deposit has no maturity date saved/)).toBeTruthy();
});

it("hides amounts, also inside sentences", async () => {
  const { container } = render(page({ privacy: true }));
  await waitFor(() => expect(container.textContent).toContain("in the Inbox"));
  expect(container.textContent).not.toMatch(/₹\s?\d/);
});

it("doesn't say all is well when it couldn't check", () => {
  const { rerender } = render(page({ attention: { data: null, failed: "Made-up failure", retry: vi.fn() } }));
  expect(screen.getByText("What needs attention couldn't be checked")).toBeTruthy();
  expect(screen.queryByText("Nothing needs your attention.")).toBeNull();
  rerender(page({ attention: { ...attention, data: { items: [], undated_deposits: 0 } } }));
  expect(screen.getByText("Nothing needs your attention.")).toBeTruthy();
});
