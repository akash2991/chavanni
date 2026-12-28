import React from "react";
import type { components } from "../../../api/schema";
import type { RangedReport } from "../../hooks/useRangedReport";
import { PanelRange, rangeText } from "../PanelRange";
import { Rupees } from "./bankShared";
import { Badge, Button, Card } from "../../../components/ui";
import { formatDayMonth, todayIst } from "../../../lib/istDate";
import { accountName, accountText, dayRange, type BankAccount, type BankOverview } from "./bankText";
import { TrendLine } from "../drawings";
import { FigureCard } from "../FigureCard";
import { SourceFile } from "./SourceFile";
import { UpdatedOn } from "../UpdatedOn";

type Lines = RangedReport<components["schemas"]["BankBalanceTrendsResponse"]>;
type Loop = BankAccount["loops"][number];

const Timeline: React.FC<{ account: BankAccount; from: string; to: string }> = ({ account, from, to }) => {
  const at = (day: string) => ((Date.parse(day) - Date.parse(from)) / (Date.parse(to) - Date.parse(from))) * 100;
  return (
    <div aria-hidden>
      <div className="relative h-2 overflow-hidden rounded-full bg-surface-track">
        {account.loops.map((x) => (
          <div
            key={x.start}
            className="absolute inset-y-0 bg-chart-main"
            style={{ left: `${at(x.start)}%`, width: `${at(x.end) - at(x.start)}%` }}
          />
        ))}
      </div>
      <div className="mt-0.5 flex justify-between text-xs text-ink-muted">
        <span>{formatDayMonth(from)}</span>
        <span>{formatDayMonth(to)}</span>
      </div>
    </div>
  );
};

const LoopFigures: React.FC<{ loop: Loop; privacy: boolean }> = ({ loop, privacy }) => (
  <div className="space-y-1">
    <div className="text-ink-muted">{dayRange(loop.start, loop.end)}</div>
    <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4">
      {(
        [["Opening", loop.opening], ["In", loop.money_in], ["Out", loop.money_out], ["Closing", loop.closing]] as const
      ).map(([name, value]) => (
        <div key={name}>
          <dt className="text-xs text-ink-muted">{name}</dt>
          <dd><Rupees value={value} privacy={privacy} /></dd>
        </div>
      ))}
    </dl>
    {!loop.closes && (
      <p className="text-loss">
        The closing balance is <Rupees value={loop.difference} privacy={privacy} /> away from opening plus in less out.
      </p>
    )}
  </div>
);

const Balance: React.FC<{ account: BankAccount; privacy: boolean }> = ({ account: a, privacy }) => (
  <div className="text-lg font-semibold sm:text-xl">
    <Rupees value={a.loops.at(-1)?.closing ?? null} privacy={privacy} whole />
  </div>
);

/** The day the newest statement ends, which is the day of the balance. */
const BalanceDay: React.FC<{ account: BankAccount; privacy: boolean }> = ({ account: a, privacy }) => (
  <UpdatedOn
    of="bank_accounts"
    id={a.id}
    subject={accountText(a, privacy)}
    fallback={
      <p className="text-sm text-ink-muted">
        {a.loops.length > 0 ? `Balance on ${formatDayMonth(a.loops.at(-1)!.end)}` : "No balance yet"}
      </p>
    }
  />
);

const Trend: React.FC<{ account: BankAccount; lines: Lines; privacy: boolean }> = ({ account: a, lines, privacy }) =>
  lines.data ? (
    <TrendLine
      label={`${accountText(a, privacy)}: balance, ${rangeText(lines.data.range)}, up to its newest statement`}
      points={lines.data.trends[a.id] ?? []}
      none="No statement in this period"
    />
  ) : (
    <p className="h-9 text-xs text-brand-ink-muted">{lines.failed ? "Line couldn't be loaded" : "Loading…"}</p>
  );

/** The control for the accounts' lines, and which days they show. */
const LinesHead: React.FC<{ lines: Lines; children?: React.ReactNode }> = ({ lines, children }) => (
  <div className="space-y-1">
    <div className="flex flex-wrap items-center justify-between gap-2">
      {children}
      <PanelRange of="Account balances" range={lines} className="ml-auto" />
    </div>
    {lines.data && (
      <p className="text-sm text-ink-muted">
        Lines: balance, {rangeText(lines.data.range)}, up to each account&apos;s newest statement and on its own scale.
      </p>
    )}
  </div>
);

/** One card per account: its last balance on record, and the shape of its past. */
export const AccountBalances: React.FC<{
  data: BankOverview;
  lines: Lines;
  owner: string;
  privacy: boolean;
  onOpen: (accountId: number) => void;
}> = ({ data, lines, owner, privacy, onOpen }) => {
  const accounts = data.accounts.filter((a) => !owner || a.owner_id === owner);
  if (accounts.length === 0) return null;
  return (
    <section className="min-w-0 space-y-2">
      <LinesHead lines={lines}>
        <h2 className="text-lg font-semibold tracking-tight">Accounts</h2>
      </LinesHead>
      <ul className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
        {accounts.map((a) => (
          <li key={a.id} className="min-w-0">
            <FigureCard
              strong
              label={accountText(a, privacy)}
              title={
                <span className="min-w-0">
                  <span className="block break-words">{a.owner_label}</span>
                  <span className="block text-xs font-normal">{accountName(a, privacy)}</span>
                </span>
              }
              className="h-full"
              figure={<Balance account={a} privacy={privacy} />}
              drawing={<Trend account={a} lines={lines} privacy={privacy} />}
              footer={
                <Button
                  variant="link"
                  size="sm"
                  aria-label={`Transactions: ${accountText(a, privacy)}`}
                  onClick={() => onOpen(a.id)}
                >
                  Transactions →
                </Button>
              }
            >
              <BalanceDay account={a} privacy={privacy} />
              {a.gaps.length > 0 && <p className="text-sm text-warning">Statements missing</p>}
            </FigureCard>
          </li>
        ))}
      </ul>
    </section>
  );
};

const AccountCard: React.FC<{ account: BankAccount; lines: Lines; from: string; to: string; privacy: boolean }> = ({
  account: a, lines, from, to, privacy,
}) => {
  const closes = a.loops.every((x) => x.closes);
  return (
    <li className="min-w-0">
      <FigureCard
        strong
        label={accountText(a, privacy)}
        title={<h2>{accountText(a, privacy)}</h2>}
        figure={<Balance account={a} privacy={privacy} />}
        drawing={<Trend account={a} lines={lines} privacy={privacy} />}
        className="h-full"
      >
        <div className="space-y-3 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
            <BalanceDay account={a} privacy={privacy} />
            <Badge tone={closes ? "gain" : "loss"}>{closes ? "Balances add up" : "Balances don't add up"}</Badge>
          </div>
          <Timeline account={a} from={from} to={to} />
          <p>
            Statements for {a.loops.map((x) => dayRange(x.start, x.end)).join(" and ")}
            {a.gaps.length === 0 && ", with no gaps"}.
          </p>
          {a.gaps.length > 0 && (
            <div className="text-warning">
              Download from {a.bank}:
              <ul className="list-disc pl-5">
                {a.gaps.map((g) => (
                  <li key={g.start}>
                    {dayRange(g.start, g.end)}
                    {g.latest && ", the newest months"}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <details>
            <summary className="cursor-pointer py-1">Opening, in, out and closing</summary>
            <div className="space-y-3 pt-1">
              {a.loops.map((x) => <LoopFigures key={x.start} loop={x} privacy={privacy} />)}
            </div>
          </details>
          <details>
            <summary className="cursor-pointer py-1">Statement files ({a.statements.length})</summary>
            <ul className="space-y-1.5 pt-1">
              {a.statements.map((s) => (
                <li key={s.file_id + s.start}>
                  <SourceFile name={s.file_name} fileId={s.file_id} privacy={privacy} />
                  <div className="text-xs text-ink-muted">{dayRange(s.start, s.end)}</div>
                </li>
              ))}
            </ul>
          </details>
        </div>
      </FigureCard>
    </li>
  );
};

export const Accounts: React.FC<{
  data: BankOverview;
  lines: Lines;
  owner: string;
  privacy: boolean;
}> = ({ data, lines, owner, privacy }) => {
  const accounts = data.accounts.filter((a) => !owner || a.owner_id === owner);
  const starts = accounts.flatMap((a) => a.loops.map((x) => x.start)).sort();
  // One scale for all, so a gap in one account shows against the others.
  const ends = [...accounts.flatMap((a) => a.loops.map((x) => x.end)), todayIst()].sort();
  return (
    <div className="space-y-4">
      {accounts.length === 0 ? (
        <Card className="p-5 text-ink-muted">No bank statements for this person yet.</Card>
      ) : (
        <>
        <LinesHead lines={lines} />
        <ul className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {accounts.map((a) => (
            <AccountCard key={a.id} account={a} lines={lines} from={starts[0]} to={ends.at(-1)!} privacy={privacy} />
          ))}
        </ul>
        </>
      )}
    </div>
  );
};
