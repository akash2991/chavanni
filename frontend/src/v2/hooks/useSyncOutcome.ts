import { useCallback, useRef, useState } from "react";

/**
 * Whether the last sync of all feeds failed, in full or in part. The shared ledger hook says so only
 * through its error message, so a message that arrives while a sync runs is that sync's.
 */
export function useSyncOutcome(setError: (message: string | null) => void) {
  const running = useRef(false);
  const [syncFailed, setSyncFailed] = useState(false);
  const setLedgerError = useCallback(
    (message: string | null) => {
      if (running.current && message !== null) setSyncFailed(true);
      setError(message);
    },
    [setError]
  );
  const runSync = useCallback(async (sync: () => Promise<void>) => {
    running.current = true;
    setSyncFailed(false);
    try {
      await sync();
    } finally {
      running.current = false;
    }
  }, []);
  return { syncFailed, setLedgerError, runSync };
}
