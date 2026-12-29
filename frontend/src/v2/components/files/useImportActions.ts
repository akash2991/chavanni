import { useState } from "react";
import type { InboxImportState } from "../../../hooks/useInboxImport";
import { ApiError } from "../../../lib/api";
import { hasUnfinishedPreview, type InboxPageProps, type LostEditDetail } from "../../../lib/inbox";

type Question = { importId: number } & (
  | { about: "undo"; lost: LostEditDetail[] }
  | { about: "replace" }
  | { about: "password" }
);

const needsPassword = (err: unknown) => err instanceof ApiError && err.status === 400 && /password/i.test(err.message);

/** Undoing an import and reading its file again: one at a time, and each asks first where something could be lost. */
export function useImportActions({
  s, onEditsLostByReverse, onReverseImport, onReadAgain,
}: Pick<InboxPageProps, "onEditsLostByReverse" | "onReverseImport"> & {
  s: Pick<InboxImportState, "startReread" | "batchItems" | "setUndoResult">;
  /** The file was read; what it would add now waits in Import. */
  onReadAgain: () => void;
}) {
  const [asking, setAsking] = useState<Question | null>(null);
  const [failed, setFailed] = useState<{ importId: number; message: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const run = async (name: "undo" | "read", importId: number, work: () => Promise<void>) => {
    setBusy(`${name}-${importId}`);
    setFailed(null);
    try {
      await work();
    } catch (err) {
      setAsking(null);
      setFailed({ importId, message: err instanceof Error ? err.message : "The server did not answer." });
    } finally {
      setBusy(null);
    }
  };
  const readAgain = (importId: number, password?: string) =>
    run("read", importId, async () => {
      try {
        await s.startReread(importId, password);
      } catch (err) {
        if (!needsPassword(err)) throw err;
        setAsking({ importId, about: "password" });
        return;
      }
      setAsking(null);
      onReadAgain();
    });
  return {
    asking, failed, busy, readAgain,
    cancel: () => setAsking(null),
    askToUndo: (importId: number) =>
      run("undo", importId, async () => {
        setAsking(null);
        // Refused here when it can't be undone, so nobody confirms in vain.
        setAsking({ importId, about: "undo", lost: await onEditsLostByReverse(importId) });
      }),
    undo: (importId: number) =>
      run("undo", importId, async () => {
        s.setUndoResult(null);
        const result = await onReverseImport(importId);
        setAsking(null);
        s.setUndoResult(result);
      }),
    askToReadAgain: (importId: number) => {
      setFailed(null);
      if (hasUnfinishedPreview(s.batchItems)) setAsking({ importId, about: "replace" });
      else void readAgain(importId);
    },
  };
}

export type ImportActions = ReturnType<typeof useImportActions>;
