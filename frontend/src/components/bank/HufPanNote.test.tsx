import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { BankScopeState } from "../../hooks/useBankScope";
import { HufPanNote } from "./HufPanNote";

afterEach(() => vi.unstubAllGlobals());

const HUF = { id: "huf:sample", label: "Sample HUF", is_huf: true, matches: [] as { pan_id: string; label: string }[] };
const scope = (more: Partial<BankScopeState>): BankScopeState => ({
  owner: "", others: [], linked: [], extraOwners: [], selectOwner: vi.fn(), refreshOwners: vi.fn(), ...more,
});
function show(state: BankScopeState) {
  const mock = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => new Response("{}"));
  vi.stubGlobal("fetch", mock);
  const onAddPan = vi.fn();
  const onLinked = vi.fn();
  render(<HufPanNote scope={state} onAddPan={onAddPan} onLinked={onLinked} />);
  return { mock, onAddPan, onLinked };
}

it("offers to add the PAN of the HUF chosen, with its name", () => {
  const { onAddPan } = show(scope({ owner: HUF.id, others: [HUF] }));
  fireEvent.click(screen.getByRole("button", { name: "Add PAN" }));
  expect(onAddPan).toHaveBeenCalledWith("Sample HUF");
});

it("links only when asked, then can undo it", async () => {
  const { mock, onLinked } = show(scope({ others: [{ ...HUF, matches: [{ pan_id: "p9", label: "Sample HUF" }] }] }));
  expect(mock).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Yes, link Sample HUF" }));
  await waitFor(() => expect(onLinked).toHaveBeenCalledWith("p9"));
  expect(JSON.parse(String(mock.mock.calls[0][1]?.body))).toEqual({ huf_id: HUF.id, pan_id: "p9" });
});

it("undoes a link from the linked person", async () => {
  const { mock, onLinked } = show(scope({ owner: "p9", linked: [{ pan_id: "p9", label: "Sample HUF" }] }));
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(onLinked).toHaveBeenCalledWith(""));
  expect(String(mock.mock.calls[0][0])).toContain("/undo");
});

it("shows nothing away from the bank pages", () => {
  show(scope({ owner: "p9", extraOwners: undefined, linked: [{ pan_id: "p9", label: "Sample HUF" }] }));
  expect(screen.queryByRole("button")).toBeNull();
});
