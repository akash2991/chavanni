import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Button, Field, Input } from "../../../components/ui";
import { formatDayMonth, todayIst } from "../../../lib/istDate";
import { Rupees } from "../bank/bankShared";
import { HIDDEN } from "../bank/bankText";
import { typedNumber } from "./saving";

type Said = components["schemas"]["SaidPaymentDto"];
type NewPayment = components["schemas"]["SaidPaymentRequest"];

/** Paid back by card or in cash: no bank row shows it, so it is marked as the person's word. */
export const SaidPayments: React.FC<{
  payments: Said[];
  privacy: boolean;
  busy: boolean;
  onAdd: (payment: NewPayment) => Promise<boolean>;
  onRemove: (id: number) => void;
}> = ({ payments, privacy, busy, onAdd, onRemove }) => {
  const [adding, setAdding] = useState(false);
  const [amount, setAmount] = useState("");
  const [day, setDay] = useState("");
  const [note, setNote] = useState("");
  return (
    <section aria-label="Paid back by card or in cash" className="space-y-2 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold">By card or in cash ({payments.length})</h3>
        {!adding && <Button size="sm" disabled={privacy} title={privacy ? HIDDEN : undefined} onClick={() => setAdding(true)}>Add one</Button>}
      </div>
      {payments.length > 0 && (
        <ul>
          {payments.map((p) => (
            <li key={p.id} className="flex items-start justify-between gap-3 border-t border-rule py-2 first:border-t-0">
              <span className="min-w-0 break-words">
                {p.note ? (privacy ? HIDDEN : p.note) : "Paid back"}
                <span className="block text-xs text-ink-muted">{p.paid_on ? formatDayMonth(p.paid_on) : "— (day not known)"} · You said so</span>
              </span>
              <span className="ml-auto shrink-0 tabular-nums"><Rupees value={p.amount} privacy={privacy} /></span>
              <Button size="sm" variant="link" disabled={busy} onClick={() => onRemove(p.id)}>Remove</Button>
            </li>
          ))}
        </ul>
      )}
      {adding && (
        <form
          aria-label="Add a payment by card or in cash"
          className="space-y-3"
          onSubmit={async (e) => {
            e.preventDefault();
            if (!(await onAdd({ amount: typedNumber(amount), paid_on: day || null, note }))) return;
            setAmount("");
            setDay("");
            setNote("");
            setAdding(false);
          }}
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Amount (₹)">
              <Input required inputMode="decimal" autoComplete="off" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </Field>
            <Field label="Date" optional description="Leave empty if you don't know it.">
              <Input type="date" max={todayIst()} value={day} onChange={(e) => setDay(e.target.value)} />
            </Field>
          </div>
          <Field label="Note" optional>
            <Input maxLength={1000} placeholder="Such as: by card, for a hotel" value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => setAdding(false)}>Cancel</Button>
            <Button size="sm" type="submit" variant="primary" loading={busy}>Add</Button>
          </div>
        </form>
      )}
    </section>
  );
};
