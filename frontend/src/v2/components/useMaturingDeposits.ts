import { useEffect, useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";

type HoldingDto = components["schemas"]["HoldingDto"];
type Detail = components["schemas"]["HoldingDetailResponse"];

export interface MaturingDeposit {
  key: string;
  instrumentId: number;
  name: string;
  /** What the bank says it will pay, or today's balance when that isn't known. */
  amount: string;
  maturityDate: string;
  /** Days from the figures' date; negative once the date has passed. */
  days: number;
}

interface Found {
  maturing: MaturingDeposit[];
  /** Deposits whose maturity date isn't known, so nobody can say when they are due. */
  undated: number;
}

const DAY_MS = 86_400_000;
const daysBetween = (from: string, to: string) =>
  Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY_MS);

/**
 * Deposits that mature within `within` days of `asOf`, soonest first. No endpoint lists maturity
 * dates, so this reads each open deposit's own detail, one at a time.
 */
export function useMaturingDeposits(panId: string, bucket: string, asOf: string, token: unknown, within: number) {
  const scope = `${panId}|${bucket}`;
  const [state, setState] = useState<{ scope: string; found: Found | null } | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const init = { signal: controller.signal };
    const person = panId ? `pan_id=${encodeURIComponent(panId)}` : "";
    const load = async () => {
      const held = await apiJson<HoldingDto[]>(
        `/api/holdings?bucket=${encodeURIComponent(bucket)}&${person}`,
        init
      );
      const maturing: MaturingDeposit[] = [];
      let undated = 0;
      for (const h of held.filter((x) => x.kind === "fixed_deposit")) {
        const detail = await apiJson<Detail>(`/api/holdings/${h.instrument_id}?${person}`, init);
        for (const fd of detail.fixed_deposits ?? []) {
          if (!fd.maturity_date) {
            undated += 1;
            continue;
          }
          const days = daysBetween(asOf, fd.maturity_date);
          if (days > within) continue;
          maturing.push({
            key: `${h.instrument_id}-${fd.account_id}`,
            instrumentId: h.instrument_id,
            name: h.name,
            amount: fd.projected_maturity_value ?? fd.balance,
            maturityDate: fd.maturity_date,
            days,
          });
        }
      }
      return { maturing: maturing.sort((a, b) => a.days - b.days), undated };
    };
    load()
      .then((found) => {
        if (!controller.signal.aborted) setState({ scope, found });
      })
      .catch(() => {
        // Shown as "couldn't check", with Try again.
        if (!controller.signal.aborted) setState({ scope, found: null });
      });
    return () => controller.abort();
  }, [scope, panId, bucket, asOf, token, within, attempt]);

  const current = state?.scope === scope ? state : null;
  return {
    data: current?.found ?? null,
    failed: current !== null && current.found === null,
    retry: () => setAttempt((n) => n + 1),
  };
}
