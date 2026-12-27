import React from "react";
import { Rupees } from "../../../components/bank/bankShared";
import { Badge, Button, Card } from "../../../components/ui";
import { Upload } from "../../../components/ui/icons";
import { formatDayMonth, todayIst } from "../../../lib/istDate";
import { accountText, dayRange, type BankAccount, type BankOverview } from "./bankText";
import { ImportStatements } from "./ImportStatements";
import { SourceFile } from "./SourceFile";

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

const AccountCard: React.FC<{ account: BankAccount; from: string; to: string; privacy: boolean }> = ({
  account: a, from, to, privacy,
}) => {
  const last = a.loops.at(-1);
  const closes = a.loops.every((x) => x.closes);
  return (
    <Card as="li" className="space-y-3 p-4 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div className="min-w-0">
          <h2 className="text-md font-semibold">{accountText(a, privacy)}</h2>
          {last && (
            <div className="text-ink-muted">
              Balance <Rupees value={last.closing} privacy={privacy} /> on {formatDayMonth(last.end)}
            </div>
          )}
        </div>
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
    </Card>
  );
};

export const Accounts: React.FC<{
  data: BankOverview;
  owner: string;
  privacy: boolean;
  importing: boolean;
  onImporting: (open: boolean) => void;
  onImported: () => void;
}> = ({ data, owner, privacy, importing, onImporting, onImported }) => {
  const accounts = data.accounts.filter((a) => !owner || a.owner_id === owner);
  const starts = accounts.flatMap((a) => a.loops.map((x) => x.start)).sort();
  // One scale for all, so a gap in one account shows against the others.
  const ends = [...accounts.flatMap((a) => a.loops.map((x) => x.end)), todayIst()].sort();
  return (
    <div className="space-y-4">
      <Button
        variant={importing ? "secondary" : "primary"}
        icon={<Upload aria-hidden />}
        aria-expanded={importing}
        onClick={() => onImporting(!importing)}
      >
        {importing ? "Close" : "Add statements"}
      </Button>
      {importing && <ImportStatements data={data} privacy={privacy} onImported={onImported} />}
      {accounts.length === 0 ? (
        <Card className="p-5 text-ink-muted">No bank statements for this person yet.</Card>
      ) : (
        <ul className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {accounts.map((a) => (
            <AccountCard key={a.id} account={a} from={starts[0]} to={ends.at(-1)!} privacy={privacy} />
          ))}
        </ul>
      )}
    </div>
  );
};
