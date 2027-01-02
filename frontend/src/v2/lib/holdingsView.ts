import { FUNDS_BUCKET, linkedBucket } from "./buckets";

/**
 * What Holdings shows. Closed is on every page but cash; performance on every asset type's; money sent, dividends and fees
 * only on the two stock types; the jar of cash in and out only on cash. With every type together, a long
 * list of holdings is a view of its own ("list"), after the figures of each type. Review has what the plan
 * says of one type, where it says anything. Rebalance is only on mutual funds.
 */
export type HoldingsView = "positions" | "list" | "closed" | "performance" | "sent" | "dividends" | "fees" | "lots" | "events" | "jar" | "review" | "rebalance";

const VIEWS: readonly string[] = [
  "positions", "list", "closed", "performance", "sent", "dividends", "fees", "lots", "events", "jar", "review", "rebalance",
] satisfies HoldingsView[];

export type StockBucket = "us_stocks" | "india_stocks";
export const isStockBucket = (bucket: string): bucket is StockBucket =>
  bucket === "us_stocks" || bucket === "india_stocks";

const queryOf = (hash: string) => new URLSearchParams(hash.split("?")[1] ?? "");

/** The view an address names. */
export function holdingsViewIn(hash: string): HoldingsView {
  const name = queryOf(hash).get("view");
  return hash.startsWith("#holdings") && name && VIEWS.includes(name) ? (name as HoldingsView) : "positions";
}

/** The asset type an address of Holdings names, or "all". Summary has no types: one with a type means that type's page. */
export function bucketIn(hash: string): string {
  return (/^#(holdings|overview)\b/.test(hash) && linkedBucket(queryOf(hash).get("bucket"))) || "all";
}

/** Whether the page of this type has the view. Open lots and ledger events are on every one. */
const hasView = (bucket: string, view: HoldingsView): boolean =>
  view === "list"
    ? bucket === "all"
    : view === "review"
    ? bucket !== "all"
    : view === "rebalance"
    ? bucket === FUNDS_BUCKET
    : view === "performance"
    ? bucket !== "all" && bucket !== "cash"
    : view === "sent" || view === "dividends" || view === "fees"
      ? isStockBucket(bucket)
      : view === "jar"
        ? bucket === "cash"
        : view !== "closed" || bucket !== "cash";

/** The view shown for the one chosen: a type without it opens on its holdings. */
export const viewFor = (bucket: string, view: HoldingsView): HoldingsView => (hasView(bucket, view) ? view : "positions");

/** What the address of Holdings says of the type and view, so a reload and Back return to them. */
export const holdingsParams = (bucket: string, view: HoldingsView): string[] => [
  ...(bucket === "all" ? [] : [`bucket=${bucket}`]),
  ...(viewFor(bucket, view) === "positions" ? [] : [`view=${view}`]),
];
