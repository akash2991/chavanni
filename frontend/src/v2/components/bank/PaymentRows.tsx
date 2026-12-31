import React, { useState } from "react";
import { Button, Card, cx } from "../../../components/ui";
import { ChevronDown } from "../../../components/ui/icons";
import { useLoaded } from "../../hooks/useLoaded";
import { LoadError } from "../LoadError";
import type { BankOverview } from "./bankText";
import { type Explained, PaymentDetail, type PaymentActions } from "./PaymentDetail";

/** A bank payment as Bank shows it, with its category to change. */
export const BankPayment: React.FC<{ txnId: number; token: unknown; privacy: boolean } & PaymentActions> = ({
  txnId, token, privacy, ...actions
}) => {
  const payment = useLoaded<Explained>(`/api/bank/transactions/${txnId}`, token);
  // Its categories and names; the period changes only its totals.
  const overview = useLoaded<BankOverview>("/api/bank/overview?period=latest", token);
  const failed = payment.failed ?? overview.failed;
  if (failed) {
    return <LoadError title="The bank payment couldn't be loaded" message={failed} onRetry={() => { payment.retry(); overview.retry(); }} />;
  }
  if (!payment.data || !overview.data) return <p role="status" className="text-ink-muted">Loading the bank payment…</p>;
  return <PaymentDetail payment={payment.data} data={overview.data} privacy={privacy} {...actions} />;
};

/** A payment in a list. Pressed, it opens what is behind it. */
export const PaymentRow: React.FC<{ line: React.ReactNode; children: React.ReactNode }> = ({ line, children }) => {
  const [open, setOpen] = useState(false);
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
      {open && <div className="space-y-3 border-t border-rule bg-surface-sunken px-4 py-3 text-sm sm:pl-8">{children}</div>}
    </li>
  );
};

const FIRST = 25;

/** The newest payments in one card, and the rest on request. */
export function PaymentList<T>({ rows, row }: { rows: T[]; row: (item: T) => React.ReactNode }) {
  const [all, setAll] = useState(false);
  return (
    <>
      <Card className="overflow-hidden">
        <ul>{(all ? rows : rows.slice(0, FIRST)).map(row)}</ul>
      </Card>
      {rows.length > FIRST && (
        <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${rows.length}`}</Button>
      )}
    </>
  );
}
