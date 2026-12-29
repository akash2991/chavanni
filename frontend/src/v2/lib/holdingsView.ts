/** What Holdings shows. Money sent, dividends and fees are only on the two stock tabs. */
export type HoldingsView = "positions" | "sent" | "dividends" | "fees" | "lots" | "events";

const VIEWS: readonly string[] = ["positions", "sent", "dividends", "fees", "lots", "events"] satisfies HoldingsView[];

export type StockBucket = "us_stocks" | "india_stocks";
export const isStockBucket = (bucket: string): bucket is StockBucket =>
  bucket === "us_stocks" || bucket === "india_stocks";

const queryOf = (hash: string) => new URLSearchParams(hash.split("?")[1] ?? "");

/** The view an address names. */
export function holdingsViewIn(hash: string): HoldingsView {
  const name = queryOf(hash).get("view");
  return hash.startsWith("#holdings") && name && VIEWS.includes(name) ? (name as HoldingsView) : "positions";
}

/** The stock tab an address names, or null. */
export function stockBucketIn(hash: string): StockBucket | null {
  const bucket = hash.startsWith("#holdings") ? queryOf(hash).get("bucket") : null;
  return bucket && isStockBucket(bucket) ? bucket : null;
}

/** What the address of Holdings says of the tab and view, so a reload and Back return to them. */
export const holdingsParams = (bucket: string, view: HoldingsView): string[] => [
  ...(isStockBucket(bucket) ? [`bucket=${bucket}`] : []),
  ...(view === "positions" ? [] : [`view=${view}`]),
];
