export interface AssetBucket {
  id: string;
  label: string;
  /** Shown in place of the label on a phone, so the whole filter fits. */
  short?: string;
}

export const FUNDS_BUCKET = "funds";

export const ASSET_BUCKETS: readonly AssetBucket[] = [
  { id: "all", label: "All" },
  { id: FUNDS_BUCKET, label: "MFs" },
  { id: "india_stocks", label: "India stocks", short: "India" },
  { id: "us_stocks", label: "US stocks", short: "US" },
  { id: "rsus", label: "RSUs" },
  { id: "esops", label: "ESOPs" },
  { id: "pms", label: "PMS" },
  { id: "nps", label: "NPS" },
  { id: "epf", label: "EPF" },
  { id: "ppf", label: "PPF" },
  { id: "fixed", label: "Fixed" },
  { id: "cash", label: "Cash" },
  { id: "metals", label: "Metals" },
  { id: "property", label: "Property" },
];

/** Types whose value only grows by interest, or is cash: none of them is ever up or down on a price. */
const WITHOUT_PRICES = new Set(["fixed", "epf", "ppf", "cash"]);

export const hasPrices = (id: string | null): boolean => !WITHOUT_PRICES.has(id ?? "all");

/** Held for safety or to live in, so what the same money would have made in an index says nothing useful. */
const WITHOUT_INDEX = new Set(["fixed", "epf", "ppf", "property"]);

export const hasIndex = (id: string): boolean => !WITHOUT_INDEX.has(id);

/** Types that get a new price most days. The others are worth what someone last entered. */
export const hasDailyPrices = (id: string): boolean => hasPrices(id) && !["property", "esops", "pms"].includes(id);

/** The second choice, shown while Metals is on. */
export const METAL_BUCKETS: readonly AssetBucket[] = [
  { id: "metals", label: "All" },
  { id: "gold", label: "Gold" },
  { id: "silver", label: "Silver" },
];

/** The asset filter that is on when `id` is chosen: Gold and Silver sit under Metals. */
export function topBucket(id: string): string {
  return METAL_BUCKETS.some((b) => b.id === id) ? "metals" : id;
}

export function bucketLabel(id: string): string {
  return [...ASSET_BUCKETS, ...METAL_BUCKETS].find((b) => b.id === id)?.label ?? id;
}

/** The asset filter an address names, or null. The upstream app's `mutual_funds` has the gold and silver funds too. */
export function linkedBucket(id: string | null): string | null {
  const own = id === "mutual_funds" ? FUNDS_BUCKET : id;
  return [...ASSET_BUCKETS, ...METAL_BUCKETS].find((b) => b.id === own)?.id ?? null;
}

/** Every filter there is, for `/api/summary-v2` to say which of them a type is under. */
export const EVERY_BUCKET = [...new Set([...ASSET_BUCKETS, ...METAL_BUCKETS].map((b) => b.id))].join(",");
