import React, { useState } from "react";
import { Button, Field, Select } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import type { RangeChoice } from "../../hooks/useRangedReport";
import { PanelRange, rangeText } from "../PanelRange";
import { Rupees } from "../bank/bankShared";
import { digitsHidden, HIDDEN, payeeText } from "../bank/bankText";
import type { PaymentActions } from "../bank/PaymentDetail";
import { BankPayment, PaymentList, PaymentRow } from "../bank/PaymentRows";
import { ClaimForm } from "./ClaimForm";
import { type Claim, type Insurance, type InsuranceRow, type InsuranceType, type Kind, KINDS, typeLabel, TYPES, whatText } from "./insuranceText";

type Common = PaymentActions & { privacy: boolean; token: unknown; claims: Claim[]; people: Insurance["people"] };

/** The bank payment behind a row, as Bank shows it, with what it is for insurance. */
const Opened: React.FC<{ row: InsuranceRow } & Common> = ({ row, privacy, token, claims, people, ...actions }) => {
  const [recording, setRecording] = useState(false);
  const claim = claims.find((c) => c.id === row.claim_id);
  const person = people.find((p) => p.label === row.owner_label) ?? people[0];
  const { decisions } = actions;
  const about = `${whatText(row)}, ${formatDayMonth(row.day)}`;
  return (
    <>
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
      <BankPayment txnId={row.txn_id!} token={token} privacy={privacy} {...actions} />
    </>
  );
};

const Row: React.FC<{ row: InsuranceRow } & Common> = ({ row, ...common }) => {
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
  return <PaymentRow line={line}><Opened row={row} {...common} /></PaymentRow>;
};

/** Every payment to and from insurers in the chosen days. A row opens the bank payment it came from. */
export const Payments: React.FC<
  { rows: InsuranceRow[]; sums: Insurance["sums"][number] | undefined; days: Insurance["range"]; range: RangeChoice; filtered: boolean } & Common
> = ({ rows, sums, days, range, filtered, ...common }) => {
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
        <PaymentList rows={rows} row={(r) => <Row key={r.txn_id ?? `hand-${r.premium_id}`} row={r} {...common} />} />
      )}
    </section>
  );
};
