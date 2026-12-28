import React, { useContext } from "react";
import type { components } from "../../api/schema";
import { QualityUiContext } from "../../components/common/QualityBadge";
import { Money } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import { useLoaded } from "../../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { useMaturingDeposits } from "./useMaturingDeposits";

type OverviewResponse = components["schemas"]["OverviewResponse"];
type MetaResponse = components["schemas"]["MetaResponse"];
type BankReconcileResponse = components["schemas"]["BankReconcileResponse"];

const MATURES_WITHIN_DAYS = 90;

interface Item {
  key: string;
  text: React.ReactNode;
  action: string;
  path: string;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

function whenDue(days: number, date: string): string {
  if (days < 0) return `matured on ${formatDayMonth(date)}`;
  if (days === 0) return "matures today";
  return `matures on ${formatDayMonth(date)}, in ${count(days, "day", "days")}`;
}

/** What the figures themselves are missing. */
function figureItems(data: OverviewResponse): Item[] {
  const items: Item[] = [];
  const add = (key: string, text: string, action: string, path: string) =>
    items.push({ key, text, action, path });
  const noPrice = data.unpriced_count - data.rate_missing_count;
  if (noPrice > 0) {
    add("price", `${count(noPrice, "holding has", "holdings have")} no price, so net worth leaves them out`, "Fix prices", "/health");
  }
  if (data.rate_missing_count > 0) {
    add("rate", `${count(data.rate_missing_count, "holding needs", "holdings need")} an exchange rate`, "Add the rate", "/health");
  }
  if (data.cost_unknown_count > 0) {
    add("cost", `${count(data.cost_unknown_count, "holding has", "holdings have")} no known cost, so gain leaves them out`, "Add costs", "/health");
  }
  const stale = data.freshness_chips.filter((c) => c.stale);
  const names = (chips: typeof stale) => chips.map((c) => c.label).join(", ");
  const feeds = stale.filter((c) => c.source_kind.startsWith("sync-"));
  const statements = stale.filter((c) => !c.source_kind.startsWith("sync-"));
  if (feeds.length > 0) add("feeds", `Prices are out of date: ${names(feeds)}`, "Open sync", "/settings?tab=system");
  if (statements.length > 0) {
    add("statements", `Statements are out of date: ${names(statements)}`, "Open Import & export", "/files?tab=import");
  }
  for (const note of data.risk_notes.filter((n) => n.link_path.startsWith("/reconcile"))) {
    add(note.note_key, note.title, note.link_label, note.link_path);
  }
  return items;
}

/** Only things to act on. Each says what is wrong and opens the screen that fixes it. */
export const Attention: React.FC<{
  data: OverviewResponse;
  panId: string;
  bucket: string;
  privacy: boolean;
}> = ({ data, panId, bucket, privacy }) => {
  const { navigate } = useContext(QualityUiContext);
  const meta = useLoaded<MetaResponse>("/api/meta", data);
  const bank = useLoaded<BankReconcileResponse>(
    `/api/bank/reconcile${panId ? `?owner=${encodeURIComponent(panId)}` : ""}`,
    data
  );
  const deposits = useMaturingDeposits(panId, bucket, data.as_of, data, MATURES_WITHIN_DAYS);

  const items = figureItems(data);
  const unmatched = bank.data?.item_count ?? 0;
  if (unmatched > 0) {
    items.push({
      key: "bank",
      text: `${count(unmatched, "investment or bank payment has", "investments and bank payments have")} no clear match`,
      action: "Match them",
      path: "/reconcile?view=bank",
    });
  }
  for (const fd of deposits.data?.maturing ?? []) {
    items.push({
      key: `fd-${fd.key}`,
      text: (
        <>
          {fd.name} {whenDue(fd.days, fd.maturityDate)}: <Money value={fd.amount} privacy={privacy} />
        </>
      ),
      action: "Open deposit",
      path: `/holdings?instrument=${fd.instrumentId}`,
    });
  }
  const review = meta.data?.pending_review_count ?? 0;
  const alerts = meta.data?.other_alert_count ?? 0;
  if (review > 0) {
    items.push({
      key: "review",
      text: `${count(review, "item waits", "items wait")} for your answer in the Inbox`,
      action: "Review",
      path: "/inbox?tab=review",
    });
  }
  if (alerts > 0) {
    items.push({ key: "alerts", text: count(alerts, "alert is open", "alerts are open"), action: "See alerts", path: "/inbox?tab=alerts" });
  }

  const checks = [
    { name: "the Inbox", ...meta, failed: meta.failed !== null },
    { name: "bank matches", ...bank, failed: bank.failed !== null },
    { name: "deposit dates", ...deposits },
  ];
  const failed = checks.filter((c) => c.failed);
  const loading = checks.some((c) => !c.failed && c.data === null);

  return (
    <section className="min-w-0 space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Needs attention</h2>
      {items.length > 0 && (
        <Card>
          <ul>
            {items.map((item) => (
              <li
                key={item.key}
                className="flex flex-wrap items-center justify-between gap-x-4 border-b border-rule px-3 py-1.5 text-base last:border-b-0"
              >
                <span className="min-w-0">{item.text}</span>
                <Button variant="link" size="sm" onClick={() => navigate?.(item.path)}>
                  {item.action} →
                </Button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {failed.length > 0 && (
        <p role="alert" className="text-sm text-error">
          Couldn&apos;t check {failed.map((c) => c.name).join(", ")}.{" "}
          <Button variant="link" size="sm" onClick={() => failed.forEach((c) => c.retry())}>
            Try again
          </Button>
        </p>
      )}
      {deposits.data !== null && deposits.data.undated > 0 && (
        <p className="text-sm text-ink-muted">
          {count(deposits.data.undated, "fixed deposit has", "fixed deposits have")} no maturity date saved,
          so {deposits.data.undated === 1 ? "it isn't" : "they aren't"} checked here.
        </p>
      )}
      {loading ? (
        <p role="status" className="text-sm text-ink-muted">
          Checking…
        </p>
      ) : (
        items.length === 0 &&
        failed.length === 0 && <p className="text-sm text-ink-muted">Nothing needs your attention.</p>
      )}
    </section>
  );
};
