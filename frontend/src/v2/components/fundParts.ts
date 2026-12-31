import { ALL_FUNDS, RUPEES, totalsFor, type Row, type ServerTotals, type Xirr } from "./holdingFigures";

export type FundsBy = "type" | "house";

/** The funds of one type or one fund house. */
export interface FundPart {
  id: string;
  label: string;
  rows: Row[];
  /** In rupees; null when none of them has a price. */
  value: number | null;
  /** Left out where the server gives no return, as for a fund house. */
  xirr?: Xirr | null;
  /** Left out for a fund house and for the small ones together, which the server doesn't add up. */
  totals?: ServerTotals;
}

/** More columns than this can't be read, so the smallest share the last one. */
const MOST = 8;
export const OTHERS = ":others";

/** What "Mutual Fund", "MF" or the company's own ending adds to a house's name. */
const ENDING =
  /[\s,]+(?:mutual funds?|mf|(?:amc|asset manage(?:ment|rs))(?:[\s,]+(?:company|co|india|private|pvt|limited|ltd)\b\.?)*)$/i;
/** How an import tells two people's folios of an unnamed house apart, such as "Mutual Fund (111Q)". */
const FOLIO_TAG = /\s\([A-Z0-9]{4}(?:-\d+)?\)$/;
/** One house that statements write in two ways. */
const SAME_HOUSE: Record<string, string> = { paragparikh: "ppfas" };

/** "HDFC Mutual Fund" as "HDFC"; null when the text names no house. */
export function fundHouse(amc: string | null | undefined): { id: string; label: string } | null {
  const label = ` ${(amc ?? "").trim()}`.replace(/\s+/g, " ").replace(FOLIO_TAG, "").replace(ENDING, "").trim();
  const key = label.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  return key === "" || key === "unknown" ? null : { id: `house:${SAME_HOUSE[key] ?? key}`, label };
}

const partOf = (row: Row, by: FundsBy): Pick<FundPart, "id" | "label" | "xirr" | "totals"> =>
  by === "house"
    ? (fundHouse(row.holding.amc) ?? { id: "house:", label: "Not known" })
    : (row.fundType ?? { id: "unknown", label: "Type not known" });

const inRupees = (rows: Row[], totals?: ServerTotals) => totalsFor(rows.map((r) => r.holding), RUPEES, totals).netWorth;

/** Every fund in one part, the largest part first and one without a value last. */
export function fundParts(rows: Row[], by: FundsBy): FundPart[] {
  const parts = new Map<string, Omit<FundPart, "value">>();
  // The largest fund's spelling names the house.
  const bySize = [...rows].sort((a, b) => Number(b.holding.market_value ?? 0) - Number(a.holding.market_value ?? 0));
  for (const row of bySize) {
    const { id, label, xirr, totals } = partOf(row, by);
    const part = parts.get(id);
    if (part) part.rows.push(row);
    else parts.set(id, { id, label, xirr, totals, rows: [row] });
  }
  return [...parts.values()]
    .map((part) => ({ ...part, value: inRupees(part.rows, part.totals) }))
    .sort((a, b) => (b.value ?? -1) - (a.value ?? -1));
}

/** The parts that get a column, and the small ones that share the last. */
export function toColumns(parts: FundPart[]): { columns: FundPart[]; others: FundPart[] } {
  if (parts.length <= MOST) return { columns: parts, others: [] };
  const others = parts.slice(MOST - 1);
  const rows = others.flatMap((p) => p.rows);
  return { columns: [...parts.slice(0, MOST - 1), { id: OTHERS, label: "Others", rows, value: inRupees(rows) }], others };
}

/** The theme's colours in their order, and a plain grey for the small ones together. */
export const columnColour = (part: FundPart, at: number): string =>
  part.id === OTHERS ? "var(--cv-ink-muted)" : `var(--cv-chart-${at + 1})`;

/** The funds by type or house, and the part that is chosen. Null when there is nothing to choose from. */
export function fundChoice(rows: Row[], wanted: FundsBy, chosenId: string) {
  const options = (["type", "house"] as const).filter((by) => fundParts(rows, by).length > 1);
  if (options.length === 0) return null;
  const by = options.includes(wanted) ? wanted : options[0];
  const { columns, others } = toColumns(fundParts(rows, by));
  const chosen = chosenId === ALL_FUNDS ? null : ([...columns, ...others].find((p) => p.id === chosenId) ?? null);
  return { by, options, columns, others, chosen, inOthers: chosen !== null && (chosen.id === OTHERS || others.includes(chosen)) };
}
export type FundChoice = NonNullable<ReturnType<typeof fundChoice>>;
