import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useSyncOutcome } from "./useSyncOutcome";

it("says a sync failed only for a message that came while it ran", async () => {
  const shown = vi.fn();
  const { result } = renderHook(() => useSyncOutcome(shown));
  act(() => result.current.setLedgerError("Something else"));
  expect(result.current.syncFailed).toBe(false);
  await act(() =>
    result.current.runSync(async () => {
      result.current.setLedgerError(null);
      result.current.setLedgerError("Some feeds couldn't be updated");
    })
  );
  expect(result.current.syncFailed).toBe(true);
  expect(shown).toHaveBeenLastCalledWith("Some feeds couldn't be updated");
  await act(() => result.current.runSync(async () => result.current.setLedgerError(null)));
  expect(result.current.syncFailed).toBe(false);
});
