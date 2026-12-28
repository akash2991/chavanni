import type { components } from "../../api/schema";
import { useLoaded } from "../../hooks/useLoaded";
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

/** Ends the address so this answer is never taken for the holdings themselves. */
const DEPOSITS = "#deposits";

/** No endpoint lists maturity dates, so this reads each open deposit's own detail. */
async function depositsHeld(address: string, init: RequestInit): Promise<{ held: HoldingDto; detail: Detail }[]> {
  const url = address.replace(DEPOSITS, "");
  const person = new URL(url, window.location.origin).searchParams.get("pan_id");
  const qs = person ? `?${new URLSearchParams({ pan_id: person })}` : "";
  const deposits = (await apiJson<HoldingDto[]>(url, init)).filter((h) => h.kind === "fixed_deposit");
  return Promise.all(
    deposits.map(async (held) => ({
      held,
      detail: await apiJson<Detail>(`/api/holdings/${held.instrument_id}${qs}`, init),
    }))
  );
}

function maturingWithin(rows: { held: HoldingDto; detail: Detail }[], asOf: string, within: number): Found {
  const maturing: MaturingDeposit[] = [];
  let undated = 0;
  for (const { held, detail } of rows) {
    for (const fd of detail.fixed_deposits ?? []) {
      if (!fd.maturity_date) {
        undated += 1;
        continue;
      }
      const days = daysBetween(asOf, fd.maturity_date);
      if (days > within) continue;
      maturing.push({
        key: `${held.instrument_id}-${fd.account_id}`,
        instrumentId: held.instrument_id,
        name: held.name,
        amount: fd.projected_maturity_value ?? fd.balance,
        maturityDate: fd.maturity_date,
        days,
      });
    }
  }
  return { maturing: maturing.sort((a, b) => a.days - b.days), undated };
}

/** Deposits that mature within `within` days of `asOf`, soonest first. */
export function useMaturingDeposits(panId: string, bucket: string, asOf: string, token: unknown, within: number) {
  const qs = new URLSearchParams({ bucket });
  if (panId) qs.set("pan_id", panId);
  const { data, failed, retry } = useLoaded(`/api/holdings?${qs}${DEPOSITS}`, token, depositsHeld);
  return { data: data && maturingWithin(data, asOf, within), failed: failed !== null, retry };
}
