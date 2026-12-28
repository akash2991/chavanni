import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Button, Field, Input } from "../../../components/ui";
import type { Decisions } from "./useDecisions";

type Payment = components["schemas"]["BankTransactionDto"];
type Rent = components["schemas"]["BankFamilyRentDto"];

const WHY = { user: "you said so", rule: "your rule", text: "the payment says rent" };

/** Every payment one way between two people, from a day on. Another amount can be a gift. */
const RuleForm: React.FC<{
  payment: Payment;
  rent: Rent;
  privacy: boolean;
  decisions: Decisions;
  onDone: () => void;
}> = ({ payment, rent, privacy, decisions, onDone }) => {
  const [start, setStart] = useState(payment.day);
  const [end, setEnd] = useState("");
  const [amount, setAmount] = useState(payment.amount);
  const plain = amount.replace(/[₹,\s]/g, "");
  const wrong = plain !== "" && !/^\d{1,13}(\.\d{1,2})?$/.test(plain);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const saved = await decisions.saveRentRule({
      payer_id: rent.payer_id, receiver_id: rent.receiver_id, start, end: end || null, amount: plain || null,
    });
    if (saved) onDone();
  };
  return (
    <form onSubmit={(e) => void save(e)} className="space-y-2">
      <p>
        Every payment from {rent.payer_label} to {rent.receiver_label} is rent for tax:
      </p>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        <Field label="From">
          <Input type="date" size="sm" required value={start} onChange={(e) => setStart(e.target.value)} />
        </Field>
        <Field label="Until (optional)">
          <Input type="date" size="sm" min={start} value={end} onChange={(e) => setEnd(e.target.value)} />
        </Field>
        <Field label="Only this amount (optional)" error={wrong ? "Type an amount in digits, such as 5,000." : undefined}>
          <Input
            type={privacy ? "password" : "text"} size="sm" inputMode="decimal" autoComplete="off"
            value={amount} onChange={(e) => setAmount(e.target.value)}
          />
        </Field>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" type="submit" loading={decisions.busy} disabled={wrong || !start}>
          Save rule
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
};

/** Whether a transfer between two family members is rent for their tax. It never counts as spending. */
export const RentForTax: React.FC<{ payment: Payment; rent: Rent; privacy: boolean; decisions: Decisions }> = ({
  payment, rent, privacy, decisions,
}) => {
  const [asking, setAsking] = useState(false);
  if (asking) {
    return <RuleForm payment={payment} rent={rent} privacy={privacy} decisions={decisions} onDone={() => setAsking(false)} />;
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span>
        <span className="text-ink-muted">Rent for tax:</span> <strong>{rent.is_rent ? "Yes" : "No"}</strong>
        {rent.source && <span className="text-ink-muted">, {WHY[rent.source]}</span>}
      </span>
      <Button size="sm" loading={decisions.busy} onClick={() => void decisions.answerRent(payment.id, !rent.is_rent)}>
        {rent.is_rent ? "Not rent" : "Rent for tax"}
      </Button>
      <Button size="sm" variant="ghost" aria-label={`Every payment from ${rent.payer_label} to ${rent.receiver_label}`} onClick={() => setAsking(true)}>
        Every payment…
      </Button>
    </div>
  );
};
