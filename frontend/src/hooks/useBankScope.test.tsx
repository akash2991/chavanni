import { act, renderHook, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { useBankScope } from "./useBankScope";

afterEach(() => vi.unstubAllGlobals());

const HUF = { id: "huf:sample", label: "Sample HUF", is_huf: true, matches: [] };
function open(onBank = true) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ others: [HUF], linked: [] }))));
  return renderHook(
    ({ bank }) => {
      const [pan, setPan] = useState("");
      return { pan, setPan, scope: useBankScope(bank, pan, setPan) };
    },
    { initialProps: { bank: onBank } }
  );
}

it("lists a HUF on bank pages, and falls back to Family on others", async () => {
  const { result, rerender } = open();
  await waitFor(() => expect(result.current.scope.extraOwners).toEqual([{ value: HUF.id, label: "Sample HUF · PAN not added" }]));
  act(() => result.current.scope.selectOwner(HUF.id));
  expect([result.current.scope.owner, result.current.pan]).toEqual([HUF.id, ""]);
  rerender({ bank: false });
  expect([result.current.scope.owner, result.current.scope.extraOwners]).toEqual(["", undefined]);
  rerender({ bank: true });
  expect(result.current.scope.owner).toBe("");
});

it("keeps a person across pages, and lets a link's person win over a HUF", async () => {
  const { result, rerender } = open();
  await waitFor(() => expect(result.current.scope.extraOwners).toHaveLength(1));
  act(() => result.current.scope.selectOwner(HUF.id));
  act(() => result.current.setPan("p1"));
  expect(result.current.scope.owner).toBe("p1");
  rerender({ bank: false });
  expect(result.current.scope.owner).toBe("p1");
});

it("asks for nothing away from the bank pages", () => {
  open(false);
  expect(fetch).not.toHaveBeenCalled();
});
