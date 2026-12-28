import React, { useState } from "react";
import { Button, Card, cx, Field, Select } from "../../../components/ui";
import { ChevronDown } from "../../../components/ui/icons";
import { formatDayMonth } from "../../../lib/istDate";
import { useLoaded } from "../../hooks/useLoaded";
import type { RangeChoice } from "../../hooks/useRangedReport";
import { LoadError } from "../LoadError";
import { PanelRange, rangeText } from "../PanelRange";
import { Rupees } from "../bank/bankShared";
import { type BankOverview, digitsHidden, HIDDEN, payeeText } from "../bank/bankText";
import { type Explained, PaymentDetail, type PaymentActions } from "../bank/PaymentDetail";
import { ClaimForm } from "./ClaimForm";
import { type Claim, type Insurance, type InsuranceRow, type InsuranceType, type Kind, KINDS, typeLabel, TYPES, whatText } from "./insuranceText";

type Common = PaymentActions & { privacy: boolean; token: unknown; claims: Claim[]; people: Insurance["people"] };

/** The bank payment behind a row, as Bank shows it, with what it is for insurance. */
const Opened: React.FC<{ row: InsuranceRow } & Common> = ({ row, privacy, token, claims, people, ...actions }) => {
  const [recording, setRecording] = useState(false);
  const claim = claims.find((c) => c.id === row.claim_id);
  const person = people.find((p) => p.label === row.owner_label) ?? people[0];
  const payment = useLoaded<Explained>(`/api/bank/transactions/${row.txn_id}`, token);
  // Its categories and names; the period changes only its totals.
  const overview = useLoaded<BankOverview>("/api/bank/overview?period=latest", token);
  const failed = payment.failed ?? overview.failed;
  const { decisions } = actions;
  const about = `${whatText(row)}, ${formatDayMonth(row.day)}`;
  return (
    <div className="space-y-3 border-t border-rule bg-surface-sunken px-4 py-3 text-sm sm:pl-8">
      <div className="grid grid-cols-1 gap-2 sm:max-w-lg sm:grid-cols-2">
        {row.direction === "in" && row.claim_id === null && (
          <Field label="What it is">
            <Select<Kind>
              label={`What it is: ${about}`}
              size="sm"
              value={row.what as Kind}
              disabled={decisions.busy}
              onValueChange={(kind) => void decisions.answerInsurance({ txn_id: row.txn_id!, kind }, "Saved.")}
              options={KINDS}
            />
          </Field>
        )}
        <Field label="Type">
          <Select<InsuranceType | "">
            label={`Type: ${about}`}
            size="sm"
            value={row.type ?? ""}
            disabled={decisions.busy}
            onValueChange={(type) => type && void decisions.answerInsurance({ txn_id: row.txn_id!, type }, "Type saved.")}
            options={[...(row.type ? [] : [{ value: "" as const, label: "Choose a type" }]), ...TYPES]}
          />
        </Field>
      </div>
      {!row.sure && (
        <div className="flex flex-wrap items-center gap-2">
          <p>
            {row.what === "maturity"
              ? "The bank names a life insurer, but not what it paid for."
              : "The bank names the insurer, but not whether this was a claim or a premium given back."}
          </p>
          <Button size="sm" disabled={decisions.busy} onClick={() => void decisions.answerInsurance({ txn_id: row.txn_id!, kind: row.what as Kind }, "Confirmed.")}>
            It is {row.what === "maturity" ? "maturity money" : "a claim"}
          </Button>
        </div>
      )}
      {row.claim_id !== null && <p>Linked to a claim{claim && <>: {privacy ? HIDDEN : claim.about}, claimed <Rupees value={claim.amount} privacy={privacy} /></>}.</p>}
      {row.what === "claim" && row.claim_id === null && person && (recording ? (
        <ClaimForm
          start={{
            pan_id: person.pan_id, type: row.type, insurer: row.insurer, about: "", day: row.day, amount: null,
            status: "paid", payments: [row.txn_id!],
          }}
          people={people} decisions={decisions} onClose={() => setRecording(false)}
        />
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-ink-muted">Claimed —. No claim is recorded for it.</p>
          <Button size="sm" onClick={() => setRecording(true)}>Record its claim</Button>
        </div>
      ))}
      {failed && <LoadError title="The bank payment couldn't be loaded" message={failed} onRetry={() => { payment.retry(); overview.retry(); }} />}
      {!failed && !(payment.data && overview.data) && <p role="status" className="text-ink-muted">Loading the bank payment…</p>}
      {payment.data && overview.data && <PaymentDetail payment={payment.data} data={overview.data} privacy={privacy} {...actions} />}
    </div>
  );
};

const Row: React.FC<{ row: InsuranceRow } & Common> = ({ row, ...common }) => {
  const [open, setOpen] = useState(false);
  const { privacy } = common;
  const line = (
    <>
      <span className="min-w-0 flex-1">
        <span className="block break-words font-semibold">{payeeText(row.insurer, privacy)}</span>
        <span className="block text-sm text-ink-muted">
          {formatDayMonth(row.day)} · {whatText(row)} · {typeLabel(row.type)}
        </span>
        <span className="block text-sm text-ink-muted">
          {row.owner_label}, {row.account ? digitsHidden(row.account, privacy) : "entered by hand"}
        </span>
      </span>
      <span className="shrink-0 text-right font-semibold tabular-nums">
        <span className="sr-only">{row.direction === "in" ? "Money in " : "Money out "}</span>
        <span aria-hidden>{row.direction === "in" ? "+ " : "− "}</span>
        <Rupees value={row.amount} privacy={privacy} />
      </span>
    </>
  );
  if (row.txn_id === null) return <li className="flex items-start gap-2 border-t border-rule py-2 pl-9 pr-3 first:border-t-0">{line}</li>;
  return (
    <li className="border-t border-rule first:border-t-0">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="motion-colors flex w-full items-start gap-2 px-3 py-2 text-left hover:bg-surface-hover focus-visible:outline-offset-[-2px]"
      >
        <ChevronDown aria-hidden className={cx("mt-1 size-3.5 shrink-0 text-ink-muted", !open && "-rotate-90")} />
        {line}
      </button>
      {open && <Opened row={row} {...common} />}
    </li>
  );
};

const FIRST = 25;

/** Every payment to and from insurers in the chosen days. A row opens the bank payment it came from. */
export const Payments: React.FC<
  { rows: InsuranceRow[]; sums: Insurance["sums"][number] | undefined; days: Insurance["range"]; range: RangeChoice; filtered: boolean } & Common
> = ({ rows, sums, days, range, filtered, ...common }) => {
  const [all, setAll] = useState(false);
  const { privacy } = common;
  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold tracking-tight">Payments</h2>
        <PanelRange of="Insurance payments" range={range} />
      </div>
      <p className="text-sm text-ink-muted">{rangeText(days)}</p>
      {sums && (
        <p className="text-sm">
          Premiums <Rupees value={sums.premium} privacy={privacy} whole /> · Claims <Rupees value={sums.claim} privacy={privacy} whole />
          {Number(sums.maturity) > 0 && <> · Maturity <Rupees value={sums.maturity} privacy={privacy} whole /></>}
          {Number(sums.premium_refund) > 0 && <> · Premiums given back <Rupees value={sums.premium_refund} privacy={privacy} whole /></>}
        </p>
      )}
      {rows.length === 0 ? (
        <p className="text-sm text-ink-muted">{filtered ? "No payment fits these filters and dates." : "No insurance payment in these dates."}</p>
      ) : (
        <Card className="overflow-hidden">
          <ul>
            {(all ? rows : rows.slice(0, FIRST)).map((r) => <Row key={r.txn_id ?? `hand-${r.premium_id}`} row={r} {...common} />)}
          </ul>
        </Card>
      )}
      {rows.length > FIRST && (
        <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${rows.length}`}</Button>
      )}
    </section>
  );
};
