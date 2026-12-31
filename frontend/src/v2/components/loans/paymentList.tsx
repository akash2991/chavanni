import React, { useState } from "react";
import { Button, Field, Input } from "../../../components/ui";
import { RecordLine } from "../bank/bankShared";
import { digitsHidden, payeeText } from "../bank/bankText";

/** A bank payment in a list, with what can be done with it. */
export const PaymentLine: React.FC<{
  payment: { day: string; payee: string; owner_label: string; account: string; amount: string };
  /** What the payment was, before whose account it is in. */
  kind: string;
  privacy: boolean;
  children?: React.ReactNode;
}> = ({ payment: p, kind, privacy, children }) => (
  <li className="space-y-1 border-t border-rule py-2 text-sm first:border-t-0">
    <RecordLine
      day={p.day}
      text={payeeText(p.payee, privacy)}
      detail={`${kind} · ${p.owner_label}, ${digitsHidden(p.account, privacy)}`}
      amount={p.amount}
      privacy={privacy}
    />
    <div className="flex flex-wrap items-center gap-x-4">{children}</div>
  </li>
);

export const friendKind = (direction: "in" | "out") => (direction === "out" ? "Lent" : "Came back");

export const FindPayments: React.FC<{ onFind: (text: string) => void }> = ({ onFind }) => {
  const [typed, setTyped] = useState("");
  return (
    <form
      className="flex items-end gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onFind(typed.trim());
      }}
    >
      <Field label="Payee or amount" className="flex-1">
        <Input value={typed} maxLength={100} onChange={(e) => setTyped(e.target.value)} />
      </Field>
      <Button type="submit">Find</Button>
    </form>
  );
};

export const MoreFound: React.FC<{ shown: number; count: number }> = ({ shown, count }) =>
  count > shown && (
    <p className="text-sm text-ink-muted">
      The newest {shown} of {count}. Search to see others.
    </p>
  );
