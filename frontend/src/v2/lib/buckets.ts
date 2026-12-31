export interface AssetBucket {
  id: string;
  label: string;
  /** Shown in place of the label on a phone, so the whole filter fits. */
  short?: string;
}

export const ASSET_BUCKETS: readonly AssetBucket[] = [
  { id: "all", label: "All" },
  { id: "mutual_funds", label: "MFs" },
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

export function isBucket(id: string): boolean {
  return [...ASSET_BUCKETS, ...METAL_BUCKETS].some((b) => b.id === id);
}

/** Every filter there is, for `/api/summary-v2` to say which of them a type is under. */
export const EVERY_BUCKET = [...new Set([...ASSET_BUCKETS, ...METAL_BUCKETS].map((b) => b.id))].join(",");
