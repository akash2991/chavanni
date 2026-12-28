import { useCallback, useEffect, useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";

type Owners = components["schemas"]["BankOtherOwnersResponse"];

const NONE: Owners = { others: [], linked: [] };

/**
 * The person chosen in the header, on the bank pages. A HUF can have bank accounts before its PAN is
 * added, so only these pages list it; choosing it leaves the PAN choice at Family, which other pages
 * show.
 */
export function useBankScope(onBankPage: boolean, selectedPan: string, selectPan: (pan: string) => void) {
  const [owners, setOwners] = useState(NONE);
  const [chosen, setChosen] = useState("");
  const [loads, setLoads] = useState(0);
  useEffect(() => {
    if (!onBankPage) {
      setChosen("");
      return;
    }
    const controller = new AbortController();
    apiJson<Owners>("/api/bank/other-owners", { signal: controller.signal })
      .then((found) => {
        if (!controller.signal.aborted) setOwners(found);
      })
      // The page itself loads from the same server and says what failed; PANs still work.
      .catch(() => undefined);
    return () => controller.abort();
  }, [onBankPage, loads]);

  const isOther = (value: string) => owners.others.some((o) => o.id === value);
  return {
    // A PAN chosen anywhere, also by a link, wins.
    owner: selectedPan || (onBankPage ? chosen : ""),
    ...owners,
    extraOwners: onBankPage
      ? owners.others.map((o) => ({ value: o.id, label: o.is_huf ? `${o.label} · PAN not added` : o.label }))
      : undefined,
    selectOwner: (value: string) => {
      setChosen(isOther(value) ? value : "");
      selectPan(isOther(value) ? "" : value);
    },
    /** Reads the list again, as after an import. */
    refreshOwners: useCallback(() => setLoads((n) => n + 1), []),
  };
}

export type BankScopeState = ReturnType<typeof useBankScope>;
