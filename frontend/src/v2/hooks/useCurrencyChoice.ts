import { useEffect, useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import type { CurrencyChoice, CurrencyView, UsdRate } from "../lib/currency";

type FxRatesOverviewResponse = components["schemas"]["FxRatesOverviewResponse"];

const CURRENCY_KEY = "chavanni_currency";

function savedChoice(): CurrencyChoice {
  try {
    const saved = localStorage.getItem(CURRENCY_KEY);
    return saved === "INR" || saved === "USD" ? saved : "original";
  } catch {
    return "original";
  }
}

export interface CurrencySwitchState {
  view: CurrencyView;
  /** Why dollars can't be chosen, when there is no exchange rate. */
  noRateReason: string | null;
  choose: (choice: CurrencyChoice) => void;
}

/** The currency chosen on this device, and the latest exchange rate to convert with. */
export function useCurrencyChoice(signedIn: boolean, dataEpoch: number): CurrencySwitchState {
  const [choice, setChoice] = useState<CurrencyChoice>(savedChoice);
  const [usdRate, setUsdRate] = useState<UsdRate | null>(null);
  const [status, setStatus] = useState<"loading" | "loaded" | "failed">("loading");

  useEffect(() => {
    if (!signedIn) return;
    const controller = new AbortController();
    apiJson<FxRatesOverviewResponse>("/api/fx-rates?limit=1", { signal: controller.signal })
      .then((res) => {
        if (controller.signal.aborted) return;
        const latest = res.recent_rates?.[0];
        const rate = Number(latest?.rate);
        setUsdRate(
          latest && Number.isFinite(rate) && rate > 0
            ? {
                rate,
                date: latest.as_of,
                source: latest.source === "manual" ? latest.source_label : "SBI",
              }
            : null
        );
        setStatus("loaded");
      })
      .catch(() => {
        // A rate that loaded before stays in use; the switch shows its date.
        if (!controller.signal.aborted) setStatus("failed");
      });
    return () => controller.abort();
  }, [signedIn, dataEpoch]);

  const noRateReason = usdRate
    ? null
    : status === "loading"
      ? "Loading the exchange rate…"
      : status === "failed"
        ? "The exchange rate couldn't be loaded, so amounts can't be shown in dollars."
        : "No exchange rate is saved, so amounts can't be shown in dollars. Add one in Settings → Sync & Backups.";

  // Without a rate the saved choice waits, and amounts keep their own currencies.
  const view = useMemo<CurrencyView>(
    () => ({ choice: choice === "USD" && !usdRate ? "original" : choice, usdRate }),
    [choice, usdRate]
  );

  const choose = (next: CurrencyChoice) => {
    setChoice(next);
    try {
      localStorage.setItem(CURRENCY_KEY, next);
    } catch {
      // Storage is full or blocked: the choice lasts until the page closes.
    }
  };

  return { view, noRateReason, choose };
}
