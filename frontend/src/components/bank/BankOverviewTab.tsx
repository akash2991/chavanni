import React, { useCallback, useState } from "react";
import { LedgerChart, type LedgerChartProps } from "../../charts/LedgerChart";
import { formatDayMonth } from "../../lib/istDate";
import { fmtCompactInrAxis } from "../../lib/tax";
import { Badge, Button, Callout, Card } from "../ui";
import { errorText, monthLabel, postJson, Rupees, type BankOverview } from "./bankShared";

type Friend = BankOverview["friends"][number];
type CategoryTotal = BankOverview["by_category"][number];

const HIDDEN = "₹ •••••";

const Figure: React.FC<{
  label: string;
  value: string;
  privacy: boolean;
  children?: React.ReactNode;
}> = ({ label, value, privacy, children }) => (
  <Card className="min-w-0 space-y-1 p-4">
    <div className="label-case text-xs font-semibold tracking-wider text-ink-muted">{label}</div>
    <div className="text-xl font-semibold">
      <Rupees value={value} privacy={privacy} whole />
    </div>
    {children && <div className="text-sm text-ink-muted">{children}</div>}
  </Card>
);

const Totals: React.FC<{ data: BankOverview; privacy: boolean }> = ({ data, privacy }) => {
  const t = data.totals;
  return (
    <div className="cv-stats grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <Figure label="Money in" value={t.money_in} privacy={privacy} />
      <Figure label="Money out" value={t.money_out} privacy={privacy} />
      <Figure label="Net" value={t.net} privacy={privacy}>
        In less out, without family transfers
      </Figure>
      <Figure label="Family transfers" value={t.family_net} privacy={privacy}>
        In <Rupees value={t.family_in} privacy={privacy} whole /> · Out{" "}
        <Rupees value={t.family_out} privacy={privacy} whole />
        {(Number(t.unseen_in) > 0 || Number(t.unseen_out) > 0) && (
          <div>
            Other side not seen: in <Rupees value={t.unseen_in} privacy={privacy} whole />, out{" "}
            <Rupees value={t.unseen_out} privacy={privacy} whole />
          </div>
        )}
      </Figure>
    </div>
  );
};

const MonthChart: React.FC<{ data: BankOverview; privacy: boolean; themeKey: string }> = ({
  data,
  privacy,
  themeKey,
}) => {
  const months = data.months;
  const buildOption: LedgerChartProps["buildOption"] = useCallback(
    (tokens) => {
      const bar = (name: string, color: string, pick: (m: (typeof months)[number]) => string) => ({
        name,
        type: "bar" as const,
        barMaxWidth: 16,
        itemStyle: { color, borderRadius: [2, 2, 0, 0] },
        data: months.map((m) => Number(pick(m))),
      });
      return {
        backgroundColor: "transparent",
        tooltip: {
          trigger: "axis" as const,
          backgroundColor: tokens.surfaceRaised,
          borderColor: tokens.rule,
          textStyle: { color: tokens.ink, fontSize: 12 },
          valueFormatter: (v: unknown) =>
            privacy ? HIDDEN : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`,
        },
        legend: { top: 0, right: 0, textStyle: { color: tokens.inkMuted, fontSize: 11 } },
        grid: { left: 56, right: 16, top: 28, bottom: 26 },
        xAxis: {
          type: "category" as const,
          data: months.map((m) => monthLabel(m.month)),
          axisLine: { lineStyle: { color: tokens.rule } },
          axisLabel: { color: tokens.inkMuted, fontSize: 11 },
        },
        yAxis: {
          type: "value" as const,
          axisLabel: {
            color: tokens.inkMuted,
            fontSize: 11,
            formatter: (v: number) => fmtCompactInrAxis(v, privacy),
          },
          splitLine: { lineStyle: { color: tokens.rule, type: "dashed" as const } },
        },
        series: [
          bar("Money in", tokens.main, (m) => m.money_in),
          bar("Money out", tokens.compare, (m) => m.money_out),
        ],
      };
    },
    [months, privacy]
  );
  return (
    <LedgerChart
      title="By month"
      subtitle="Without family transfers and reversed payments"
      ariaSummary="Bar chart of money in and money out for each month."
      headingLevel={2}
      themeKey={`${themeKey}-${privacy}`}
      buildOption={buildOption}
      tableHeaders={["Month", "Money in (₹)", "Money out (₹)"]}
      tableRows={months.map((m) => [
        monthLabel(m.month),
        privacy ? HIDDEN : m.money_in,
        privacy ? HIDDEN : m.money_out,
      ])}
    />
  );
};

const CategoryList: React.FC<{
  title: string;
  rows: CategoryTotal[];
  total: string;
  labels: Map<string, string>;
  privacy: boolean;
  onOpen: (category: string) => void;
}> = ({ title, rows, total, labels, privacy, onOpen }) => (
  <Card as="section" className="min-w-0 p-4">
    <h2 className="mb-2 text-base font-semibold tracking-tight">{title}</h2>
    {rows.length === 0 && <p className="text-sm text-ink-muted">Nothing here.</p>}
    <ul className="space-y-2">
      {rows.map((row) => {
        const share = Number(total) > 0 ? (Number(row.amount) / Number(total)) * 100 : 0;
        return (
          <li key={`${row.category}-${row.direction}`}>
            <div className="flex items-baseline justify-between gap-3">
              <Button variant="link" size="sm" onClick={() => onOpen(row.category)}>
                {labels.get(row.category) ?? row.category}
              </Button>
              <span className="whitespace-nowrap">
                <Rupees value={row.amount} privacy={privacy} whole />{" "}
                <span className="text-xs text-ink-muted">×{row.count}</span>
              </span>
            </div>
            <div className="mt-1 h-1.5 overflow-hidden rounded-item bg-surface-track" aria-hidden>
              <div className="h-full bg-chart-main" style={{ width: `${Math.min(share, 100)}%` }} />
            </div>
          </li>
        );
      })}
    </ul>
  </Card>
);

const FriendRow: React.FC<{ friend: Friend; privacy: boolean; onChanged: () => void }> = ({
  friend,
  privacy,
  onChanged,
}) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const answer = async (isLoan: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await postJson("/api/bank/loans", { txn_id: friend.txn_id, is_loan: isLoan });
      onChanged();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  const open = Number(friend.open_balance);
  return (
    <li className="space-y-1 border-t border-rule px-4 py-2.5 first:border-t-0">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div className="min-w-0">
          <span className="font-semibold">{friend.name}</span>{" "}
          {!friend.confirmed && <Badge tone="warning">Is this a loan?</Badge>}
          <div className="text-sm text-ink-muted">
            Paid <Rupees value={friend.lent} privacy={privacy} whole /> · Got back{" "}
            <Rupees value={friend.returned} privacy={privacy} whole /> · Last on{" "}
            {formatDayMonth(friend.last_day)}
          </div>
        </div>
        <div className="ml-auto text-right">
          <div className="font-semibold">
            <Rupees value={String(Math.abs(open))} privacy={privacy} whole />
          </div>
          <div className="text-xs text-ink-muted">
            {open > 0 ? "They owe you" : open < 0 ? "You owe them" : "Settled"}
          </div>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        {!friend.confirmed && (
          <Button size="sm" disabled={busy} onClick={() => void answer(true)}>
            Yes, a loan
          </Button>
        )}
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => void answer(false)}>
          Not a loan
        </Button>
      </div>
      {error && <Callout tone="error">{error}</Callout>}
    </li>
  );
};

const Loops: React.FC<{ data: BankOverview; privacy: boolean }> = ({ data, privacy }) => {
  const accounts = new Map(data.accounts.map((a) => [a.id, a]));
  return (
    <Card as="section">
      <h2 className="px-4 pt-3 text-base font-semibold tracking-tight">Accounts</h2>
      <p className="px-4 pb-2 text-sm text-ink-muted">
        Opening balance plus money in, less money out, must equal the closing balance.
      </p>
      <ul>
        {data.loops.map((loop) => {
          const account = accounts.get(loop.account_id);
          return (
            <li key={`${loop.account_id}-${loop.start}`} className="border-t border-rule px-4 py-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold">
                  {account?.owner_label} · {account?.bank} ••{account?.last4}
                </span>
                <Badge tone={loop.closes ? "gain" : "loss"}>
                  {loop.closes ? "Balances" : "Doesn't balance"}
                </Badge>
              </div>
              <div className="text-sm text-ink-muted">
                {formatDayMonth(loop.start)} to {formatDayMonth(loop.end)}
              </div>
              <dl className="mt-1 grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
                {(
                  [
                    ["Opening", loop.opening],
                    ["In", loop.money_in],
                    ["Out", loop.money_out],
                    ["Closing", loop.closing],
                  ] as const
                ).map(([name, value]) => (
                  <div key={name}>
                    <dt className="text-ink-muted">{name}</dt>
                    <dd>
                      <Rupees value={value} privacy={privacy} />
                    </dd>
                  </div>
                ))}
              </dl>
            </li>
          );
        })}
      </ul>
    </Card>
  );
};

export const BankOverviewTab: React.FC<{
  data: BankOverview;
  privacy: boolean;
  themeKey: string;
  onOpenCategory: (category: string) => void;
  onChanged: () => void;
}> = ({ data, privacy, themeKey, onOpenCategory, onChanged }) => {
  const labels = new Map(data.categories.map((c) => [c.key, c.label]));
  const apart = new Set(["family_transfer", "reversed"]);
  const side = (direction: "in" | "out") =>
    data.by_category.filter((c) => c.direction === direction && !apart.has(c.category));
  return (
    <div className="space-y-4">
      <Totals data={data} privacy={privacy} />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <CategoryList
          title="Where money went"
          rows={side("out")}
          total={data.totals.money_out}
          labels={labels}
          privacy={privacy}
          onOpen={onOpenCategory}
        />
        <CategoryList
          title="Where money came from"
          rows={side("in")}
          total={data.totals.money_in}
          labels={labels}
          privacy={privacy}
          onOpen={onOpenCategory}
        />
      </div>
      {data.months.length > 0 && <MonthChart data={data} privacy={privacy} themeKey={themeKey} />}
      {data.friends.length > 0 && (
        <Card as="section">
          <h2 className="px-4 pt-3 text-base font-semibold tracking-tight">Lent to friends</h2>
          <p className="px-4 pb-2 text-sm text-ink-muted">
            Across all accounts and years. Suggestions count only after you confirm them.
          </p>
          <ul>
            {data.friends.map((f) => (
              <FriendRow key={f.txn_id} friend={f} privacy={privacy} onChanged={onChanged} />
            ))}
          </ul>
        </Card>
      )}
      <Loops data={data} privacy={privacy} />
    </div>
  );
};
