import { useCallback, useEffect, useState } from "react";
import type { components } from "../api/schema";
import { apiJson } from "../lib/api";

type Owner = components["schemas"]["BankAccountOwnerDto"];

export interface ExtraOwner {
  value: string;
  label: string;
}

/**
 * The person chosen in the header, on the bank pages. A HUF has bank accounts but no PAN here, so
 * only these pages list it; choosing it leaves the PAN choice at Family, which other pages show.
 */
export function useBankScope(onBankPage: boolean, selectedPan: string, selectPan: (pan: string) => void) {
  const [extraOwners, setExtraOwners] = useState<ExtraOwner[]>([]);
  const [chosen, setChosen] = useState("");
  const [loads, setLoads] = useState(0);
  useEffect(() => {
    if (!onBankPage) {
      setChosen("");
      return;
    }
    const controller = new AbortController();
    apiJson<Owner[]>("/api/bank/other-owners", { signal: controller.signal })
      .then((owners) => {
        if (controller.signal.aborted) return;
        setExtraOwners(owners.map((o) => ({ value: o.id, label: o.label })));
      })
      // The page itself loads from the same server and says what failed; PANs still work.
      .catch(() => undefined);
    return () => controller.abort();
  }, [onBankPage, loads]);

  // A PAN chosen anywhere, also by a link, wins.
  const owner = selectedPan || (onBankPage ? chosen : "");
  const isExtra = (value: string) => extraOwners.some((o) => o.value === value);
  return {
    owner,
    extraOwners: onBankPage ? extraOwners : undefined,
    selectOwner: (value: string) => {
      setChosen(isExtra(value) ? value : "");
      selectPan(isExtra(value) ? "" : value);
    },
    /** Reads the list again, as after an import. */
    refreshOwners: useCallback(() => setLoads((n) => n + 1), []),
  };
}
