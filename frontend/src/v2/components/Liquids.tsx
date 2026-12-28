import React, { useId, useState } from "react";
import type { components } from "../../api/schema";
import { LoadError } from "./LoadError";
import { DualMoney } from "./money/DualMoney";
import { Money } from "../../components/money/Money";
import { Badge, Button, Card } from "../../components/ui";
import { ChevronDown, ChevronRight } from "../../components/ui/icons";
import { chartSwatches } from "../../lib/overview";
import { useCurrency } from "../lib/currency";
import type { ScopedReport } from "../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { CardsOrTable } from "./FigureCard";
import { digitsHidden } from "./bank/bankText";
import { OneMark } from "./OneMark";
import { UpdatedOn } from "./UpdatedOn";

type Response = components["schemas"]["LiquidsResponse"];
type Amount = components["schemas"]["LiquidAmountDto"];
type Owner = components["schemas"]["LiquidOwnerDto"];
type Part = "bank" | "us_wallet" | "liquid_funds";

interface PartInfo {
  id: Part;
  label: string;
  none: string;
  colour: string;
}

const PARTS: PartInfo[] = [
  { id: "bank", label: "Bank", none: "No bank statement imported yet.", colour: chartSwatches[0] },
  { id: "us_wallet", label: "US wallet", none: "No dollar cash at a US broker.", colour: chartSwatches[1] },
  { id: "liquid_funds", label: "Liquid mutual funds", none: "No liquid, overnight or money market fund.", colour: chartSwatches[2] },
];

const Value: React.FC<{ amount: Amount; privacy: boolean }> = ({ amount, privacy }) => (
  <>
    <DualMoney value={amount.value} native={amount.native_value} nativeCurrency="USD" privacy={privacy} />
    {!amount.complete && amount.value !== null && (
      <span className="block text-xs font-normal text-warning">Incomplete</span>
    )}
  </>
);

const ownerName = (owner: Owner) => owner.label ?? "Without an owner";

const Accounts: React.FC<{ data: Response; owner: Owner; privacy: boolean }> = ({ data, owner, privacy }) => (
  <ul className="space-y-1 pl-3">
    {data.bank_accounts
      .filter((a) => a.owner_id === owner.id)
      .map((a) => (
        <li key={a.id}>
          <div className="flex flex-wrap justify-between gap-x-3 text-ink-muted">
            <span>{digitsHidden(a.label, privacy)}</span>
            <Money value={a.balance} privacy={privacy} />
          </div>
          <UpdatedOn
            of="bank_accounts"
            id={a.id}
            subject={a.label}
            fallback={
              <p className="text-xs text-ink-muted">
                {a.as_of === null ? "No statement" : `Updated ${formatDayMonth(a.as_of)}`}{" "}
                {a.old && <Badge>Old</Badge>}
              </p>
            }
          />
        </li>
      ))}
  </ul>
);

/** Who has one part of the money, and in which bank account. */
const PartOwners: React.FC<{ data: Response; part: PartInfo; id: string; privacy: boolean }> = ({
  data,
  part,
  id,
  privacy,
}) => (
  <div id={id} role="region" aria-label={`${part.label}, by person`} className="border-t border-rule p-3 text-sm sm:p-4">
    <ul className="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2 xl:grid-cols-3">
      {data.owners
        .filter((o) => o[part.id] !== null)
        .map((o) => (
          <li key={o.id ?? "none"} className="min-w-0 space-y-1">
            <div className="flex flex-wrap justify-between gap-x-3 font-semibold">
              <span>{ownerName(o)}</span>
              <span className="text-right">
                <Value amount={o[part.id]!} privacy={privacy} />
              </span>
            </div>
            {part.id === "bank" && <Accounts data={data} owner={o} privacy={privacy} />}
          </li>
        ))}
    </ul>
  </div>
);

const PartFigure: React.FC<{
  part: PartInfo;
  amount: Amount | null;
  open: boolean;
  controls: string;
  onToggle: () => void;
  privacy: boolean;
}> = ({ part, amount, open, controls, onToggle, privacy }) => {
  const view = useCurrency();
  const name = (
    <>
      <span aria-hidden className={`size-2 shrink-0 rounded-full ${part.colour}`} />
      {part.label}
    </>
  );
  return (
    <div role="group" aria-label={part.label} className="min-w-0 space-y-0.5">
      {amount ? (
        <Button
          variant="link"
          size="sm"
          aria-expanded={open}
          aria-controls={open ? controls : undefined}
          aria-label={`${part.label}: ${open ? "hide" : "show"} each person's`}
          onClick={onToggle}
        >
          {name}
          {open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
        </Button>
      ) : (
        <p className="flex min-h-7 items-center gap-2 text-sm text-ink-muted">{name}</p>
      )}
      {amount ? (
        <>
          <div className="flex flex-wrap items-baseline gap-x-2 text-lg font-semibold">
            <Value amount={amount} privacy={privacy} />
            {amount.share_pct && (
              <span className="text-sm font-normal tabular-nums text-ink-muted">{amount.share_pct}%</span>
            )}
          </div>
          {/* With both currencies on, the total is in rupees, so dollars alone can't be compared with it. */}
          {amount.native_value !== null && amount.value !== null && view.choice === "original" && (
            <p className="text-sm text-ink-muted">
              <Money value={amount.value} privacy={privacy} keepCurrency />
            </p>
          )}
        </>
      ) : (
        <p className="text-sm text-ink-muted">{part.none}</p>
      )}
    </div>
  );
};

const LiquidsCard: React.FC<{ data: Response; privacy: boolean }> = ({ data, privacy }) => {
  const [open, setOpen] = useState<Part | null>(null);
  const id = useId();
  const opened = PARTS.find((p) => p.id === open && data[p.id] !== null);
  const shares = PARTS.map((p) => ({ ...p, pct: Number(data[p.id]?.share_pct ?? 0) })).filter((p) => p.pct > 0);
  return (
    <Card className="overflow-hidden">
      <div className="grid grid-cols-1 gap-x-8 gap-y-4 p-3 sm:p-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,3fr)]">
        <div role="group" aria-label="Total liquids" className="space-y-0.5">
          <p className="flex min-h-7 items-center text-sm text-ink-muted">Total</p>
          <div className="text-xl font-semibold">
            <Money value={data.total.value} privacy={privacy} />
          </div>
          <Notes data={data} privacy={privacy} />
        </div>
        <div className="min-w-0 space-y-3">
          {shares.length > 1 && (
            <div aria-hidden className="flex h-2 gap-0.5 overflow-hidden rounded-full">
              {shares.map((p) => (
                <div key={p.id} className={`min-w-1 ${p.colour}`} style={{ flexGrow: p.pct, flexBasis: 0 }} />
              ))}
            </div>
          )}
          <div className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-3">
            {PARTS.map((p) => (
              <PartFigure
                key={p.id}
                part={p}
                amount={data[p.id]}
                open={opened?.id === p.id}
                controls={id}
                onToggle={() => setOpen(opened?.id === p.id ? null : p.id)}
                privacy={privacy}
              />
            ))}
          </div>
        </div>
      </div>
      {opened && <PartOwners data={data} part={opened} id={id} privacy={privacy} />}
    </Card>
  );
};

const LiquidsTable: React.FC<{ data: Response; privacy: boolean }> = ({ data, privacy }) => {
  const cell = (amount: Amount | null) =>
    amount ? <Value amount={amount} privacy={privacy} /> : <span className="text-ink-muted">None</span>;
  return (
    <Card className="overflow-x-auto">
      <table className="cv-ledger-table" aria-label="Liquids">
        <thead>
          <tr>
            <th>Person</th>
            {PARTS.map((p) => (
              <th key={p.id} className="num hidden sm:table-cell">
                {p.label}
              </th>
            ))}
            <th className="num">Total</th>
          </tr>
        </thead>
        <tbody>
          {data.owners.map((o) => (
            <tr key={o.id ?? "none"}>
              <td>
                {ownerName(o)}
                <dl className="text-xs text-ink-muted sm:hidden">
                  {PARTS.filter((p) => o[p.id] !== null).map((p) => (
                    <div key={p.id} className="flex flex-wrap gap-x-2">
                      <dt>{p.label}</dt>
                      <dd>
                        <Value amount={o[p.id]!} privacy={privacy} />
                      </dd>
                    </div>
                  ))}
                </dl>
              </td>
              {PARTS.map((p) => (
                <td key={p.id} className="num hidden sm:table-cell">
                  {cell(o[p.id])}
                </td>
              ))}
              <td className="num font-semibold">
                <Value amount={o.total} privacy={privacy} />
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td>Total</td>
            {PARTS.map((p) => (
              <td key={p.id} className="num hidden sm:table-cell">
                {cell(data[p.id])}
              </td>
            ))}
            <td className="num">
              <Value amount={data.total} privacy={privacy} />
            </td>
          </tr>
        </tfoot>
      </table>
    </Card>
  );
};

/** What to know before relying on the total. */
const Notes: React.FC<{ data: Response; privacy: boolean }> = ({ data, privacy }) => (
  <>
    {data.old_count + data.missing.length > 0 && (
      <p className="flex items-center gap-1 text-sm text-warning">
        {[
          data.missing.length > 0 && "Incomplete",
          data.old_count > 0 && `${data.old_count} old ${data.old_count === 1 ? "balance" : "balances"}`,
        ]
          .filter(Boolean)
          .join(" · ")}
        <OneMark
          subject="total liquids"
          privacy={privacy}
          notes={[
            data.old_count > 0 && data.oldest && {
              label: "Old bank balances",
              note: `It includes ${data.old_count}, the oldest from ${formatDayMonth(data.oldest)}.`,
            },
            data.missing.length > 0 && {
              label: "Not included",
              note: `${data.missing.map((m) => digitsHidden(m, privacy)).join("; ")}.`,
            },
          ]}
        />
      </p>
    )}
  </>
);

/** Money that can be used soon: in the bank, in dollars at a US broker, and in liquid funds. */
export const Liquids: React.FC<{ report: ScopedReport<Response>; privacy: boolean }> = ({ report, privacy }) => {
  const { data, failed, retry } = report;
  if (failed) return <LoadError title="Liquids couldn't be loaded" message={failed} onRetry={retry} />;
  if (!data) {
    return (
      <p role="status" className="text-sm text-ink-muted">
        Adding up liquid money…
      </p>
    );
  }
  if (data.owners.length === 0 && data.missing.length === 0) return null;
  return (
    <CardsOrTable
      title="Liquids"
      table={
        <>
          <LiquidsTable data={data} privacy={privacy} />
          <Notes data={data} privacy={privacy} />
        </>
      }
    >
      <LiquidsCard data={data} privacy={privacy} />
    </CardsOrTable>
  );
};
