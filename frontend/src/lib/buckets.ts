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
  { id: "etfs", label: "ETFs" },
  { id: "nps", label: "NPS" },
  { id: "fixed_gold", label: "Fixed/Gold" },
];

export function bucketLabel(id: string): string {
  return ASSET_BUCKETS.find((b) => b.id === id)?.label ?? id;
}
