import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Badge, Button, Card, Field, Input, Select } from "../../../components/ui";
import { formatDayMonth, todayIst } from "../../../lib/istDate";
import { Rupees } from "../bank/bankShared";
import { payeeText } from "../bank/bankText";
import type { Decisions } from "../bank/useDecisions";
import { typedNumber } from "../loans/saving";
import { EVERY } from "../recurring/recurringText";
import { type Insurance, type InsuranceType, typeLabel, TYPES } from "./insuranceText";

type Every = components["schemas"]["HandPremiumRequest"]["every"];
const OFTEN = [
  ...EVERY.filter((e) => ["monthly", "quarterly", "half_yearly", "yearly"].includes(e.value)),
  { value: "once", label: "Once, or for several years" },
] as { value: Every; label: string }[];

const AddForm: React.FC<{ people: Insurance["people"]; owner: string; decisions: Decisions; onClose: () => void }> = ({
  people, owner, decisions, onClose,
}) => {
  const [panId, setPanId] = useState(people.some((p) => p.pan_id === owner) ? owner : people[0].pan_id);
  const [type, setType] = useState<InsuranceType>("health");
  const [insurer, setInsurer] = useState("");
  const [amount, setAmount] = useState("");
  const [day, setDay] = useState(todayIst());
  const [every, setEvery] = useState<Every>("yearly");
  const [last4, setLast4] = useState("");
  return (
    <form
      aria-label="Add a premium"
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        void decisions
          .addPremium({ pan_id: panId, type, insurer, amount: typedNumber(amount), day, every, last4 })
          .then((saved) => saved && onClose());
      }}
    >
      <div className="grid grid-cols-1 items-end gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Person">
          <Select label="Person" value={panId} onValueChange={setPanId} options={people.map((p) => ({ value: p.pan_id, label: p.label }))} />
        </Field>
        <Field label="Type"><Select<InsuranceType> label="Type" value={type} onValueChange={setType} options={TYPES} /></Field>
        <Field label="Insurer"><Input required autoFocus maxLength={80} autoComplete="off" value={insurer} onChange={(e) => setInsurer(e.target.value)} /></Field>
        <Field label="Premium (₹)"><Input required inputMode="decimal" autoComplete="off" value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
        <Field label="Paid on"><Input required type="date" max={todayIst()} value={day} onChange={(e) => setDay(e.target.value)} /></Field>
        <Field label="How often"><Select<Every> label="How often" value={every} onValueChange={setEvery} options={OFTEN} /></Field>
        <Field label="Policy number, last 4 (optional)"><Input maxLength={4} autoComplete="off" value={last4} onChange={(e) => setLast4(e.target.value)} /></Field>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" size="sm" loading={decisions.busy}>Save</Button>
        <Button size="sm" disabled={decisions.busy} onClick={onClose}>Cancel</Button>
      </div>
    </form>
  );
};

/** Premiums that no statement here shows, such as those paid by card. */
export const ByHand: React.FC<{ data: Insurance; owner: string; privacy: boolean; decisions: Decisions }> = ({ data, owner, privacy, decisions }) => {
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<number | null>(null);
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Entered by hand</h2>
      <Card className="space-y-3 p-4 text-sm">
        <p className="text-ink-muted">
          For a premium paid by card, or from an account whose statements aren&apos;t here. If its bank payment turns up later, only that one is counted.
        </p>
        {data.by_hand.length > 0 && (
          <ul>
            {data.by_hand.map((p) => {
              const name = `${payeeText(p.insurer, privacy)}, ${formatDayMonth(p.day)}`;
              return (
                <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-rule py-2 first:border-t-0">
                  <div className="min-w-0">
                    <div>{payeeText(p.insurer, privacy)} · {typeLabel(p.type)}</div>
                    <div className="text-ink-muted">{p.owner_label} · {formatDayMonth(p.day)}</div>
                    {p.in_bank && <Badge>Found in the bank, so not counted here</Badge>}
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="tabular-nums"><Rupees value={p.amount} privacy={privacy} /></span>
                    {removing === p.id ? (
                      <>
                        <Button size="sm" disabled={decisions.busy} aria-label={`Yes, remove ${name}`} onClick={() => void decisions.removePremium(p.id).then(() => setRemoving(null))}>
                          Yes, remove
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setRemoving(null)}>Keep</Button>
                      </>
                    ) : (
                      <Button size="sm" variant="ghost" aria-label={`Remove ${name}`} onClick={() => setRemoving(p.id)}>Remove</Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {adding ? (
          <AddForm people={data.people} owner={owner} decisions={decisions} onClose={() => setAdding(false)} />
        ) : (
          data.people.length > 0 && <Button size="sm" onClick={() => setAdding(true)}>Add a premium</Button>
        )}
      </Card>
    </section>
  );
};
