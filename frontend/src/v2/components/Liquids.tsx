import React from "react";
import type { components } from "../../api/schema";
import { LoadError } from "./LoadError";
import { DualMoney } from "./money/DualMoney";
import { Money } from "../../components/money/Money";
import { Badge, Card } from "../../components/ui";
import type { ScopedReport } from "../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { CardsOrTable, FigureCard } from "./FigureCard";
import { digitsHidden } from "./bank/bankText";
import { OneMark } from "./OneMark";
import { UpdatedOn } from "./UpdatedOn";

type Response = components["schemas"]["LiquidsResponse"];
type Amount = components["schemas"]["LiquidAmountDto"];
type Owner = components["schemas"]["LiquidOwnerDto"];
type Part = "bank" | "us_wallet" | "liquid_funds";

const PARTS: { id: Part; label: string; none: string }[] = [
  { id: "bank", label: "Bank", none: "No bank statement imported yet." },
  { id: "us_wallet", label: "US wallet", none: "No dollar cash at a US broker." },
  { id: "liquid_funds", label: "Liquid mutual funds", none: "No liquid, overnight or money market fund." },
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

const PartCard: React.FC<{ data: Response; part: (typeof PARTS)[number]; privacy: boolean }> = ({
  data,
  part,
  privacy,
}) => {
  const amount = data[part.id];
  const owners = data.owners.filter((o) => o[part.id] !== null);
  return (
    <FigureCard
      label={part.label}
      figure={
        amount && (
          <div className="text-lg font-semibold">
            <Value amount={amount} privacy={privacy} />
          </div>
        )
      }
    >
      {amount ? (
        <details className="text-sm">
          <summary className="min-h-6 cursor-pointer py-1 text-ink-muted">
            By person<span className="sr-only">, {part.label}</span>
          </summary>
          <ul className="space-y-2 pt-1">
            {owners.map((o) => (
              <li key={o.id ?? "none"} className="space-y-1">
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
        </details>
      ) : (
        <p className="text-sm text-ink-muted">{part.none}</p>
      )}
    </FigureCard>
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
      <ul className="grid grid-cols-1 items-start gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <li className="min-w-0">
          <FigureCard
            strong
            label="Total liquids"
            figure={
              <div className="text-xl font-semibold">
                <Money value={data.total.value} privacy={privacy} />
              </div>
            }
          >
            <Notes data={data} privacy={privacy} />
          </FigureCard>
        </li>
        {PARTS.map((p) => (
          <li key={p.id} className="min-w-0">
            <PartCard data={data} part={p} privacy={privacy} />
          </li>
        ))}
      </ul>
    </CardsOrTable>
  );
};
