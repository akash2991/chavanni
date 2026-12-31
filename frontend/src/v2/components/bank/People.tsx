import React, { useState } from "react";
import { monthLabel, Rupees } from "./bankShared";
import { Badge, Button, Card } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import type { components } from "../../../api/schema";
import { count, payeeText, type BankOverview } from "./bankText";
import { FriendCash, FriendPayments } from "../loans/FriendLoan";
import { PaidBar } from "../loans/PaidBar";
import { friendKind, PaymentLine } from "../loans/paymentList";
import { PaymentNote } from "./PaymentNote";
import type { Decisions } from "./useDecisions";

type Friend = components["schemas"]["BankFriendDto"];
type Unnamed = components["schemas"]["FriendPaymentDto"];
type Task = "payments" | "cash";
type FamilyFlow = BankOverview["family"][number];
type Missing = FamilyFlow["missing"][number];

/** What the amount left is. The server says when a few rupees don't matter; they are still shown. */
const leftName = ({ settled, open_balance }: Friend) => {
  const open = Number(open_balance);
  if (settled) return open > 0 ? "Settled, short by" : open < 0 ? "Settled, over by" : "Settled";
  return open < 0 ? "You owe them" : "They owe you";
};

const FriendRow: React.FC<{
  friend: Friend;
  privacy: boolean;
  decisions: Decisions;
  onTask: (task: Task) => void;
}> = ({ friend: f, privacy, decisions, onTask }) => {
  const txnId = f.txn_id;
  const name = payeeText(f.name, privacy);
  const cash = f.cash.length > 0;
  return (
    <li className="space-y-1 border-t border-rule px-4 py-2.5 first:border-t-0">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-semibold break-words">{name}</div>
          <div className="text-sm text-ink-muted">
            Lent <Rupees value={f.lent} privacy={privacy} whole />
            {f.last_day && ` · Last on ${formatDayMonth(f.last_day)}`}
          </div>
        </div>
      </div>
      <PaidBar
        paidName={cash ? "Back by bank" : "Got back"}
        paid={f.returned_bank}
        cash={cash ? { amount: f.returned_cash, pct: f.cash_pct } : undefined}
        leftName={leftName(f)}
        left={f.open_balance.replace("-", "")}
        pct={f.returned_pct && (Number(f.returned_pct) - Number(f.cash_pct)).toFixed(1)}
        privacy={privacy}
      />
      <div className="flex flex-wrap items-center gap-2">
        {!f.confirmed && (
          <>
            <Badge tone="warning">Suggestion</Badge>
            <span className="text-sm text-ink-muted">{f.why}</span>
            <Button size="sm" disabled={decisions.busy} aria-label={`Yes, a loan: ${name}`} onClick={() => txnId !== null && void decisions.answerLoan(txnId, true)}>
              Yes, a loan
            </Button>
          </>
        )}
        {f.confirmed && (
          <>
            <Button size="sm" aria-label={`Payments: ${name}`} onClick={() => onTask("payments")}>Payments</Button>
            <Button size="sm" aria-label={`Cash: ${name}`} onClick={() => onTask("cash")}>Cash</Button>
          </>
        )}
        {txnId !== null && !cash && (
          <Button size="sm" variant="ghost" disabled={decisions.busy} aria-label={`Not a loan: ${name}`} onClick={() => void decisions.answerLoan(txnId, false)}>
            Not a loan
          </Button>
        )}
      </div>
      {f.confirmed && Number(f.lent) === 0 && (
        <p className="text-sm text-ink-muted">No payment to them is linked. If you lent it first, find that payment in Payments.</p>
      )}
    </li>
  );
};

export const Friends: React.FC<{ friends: Friend[]; unnamed: Unnamed[]; privacy: boolean; decisions: Decisions }> = ({
  friends, unnamed, privacy, decisions,
}) => {
  const [task, setTask] = useState<{ task: Task; id: string } | null>(null);
  const chosen = friends.find((f) => f.id === task?.id && f.confirmed);
  const names = friends.filter((f) => f.confirmed).map((f) => f.name);
  const dialog = { privacy, decisions, onClose: () => setTask(null) };
  const settled = friends.filter((f) => f.confirmed && f.settled);
  const open = friends.filter((f) => !settled.includes(f));
  const rows = (list: Friend[]) => (
    <ul>
      {list.map((f) => (
        <FriendRow key={f.id} friend={f} privacy={privacy} decisions={decisions} onTask={(t) => setTask({ task: t, id: f.id })} />
      ))}
    </ul>
  );
  return (
    <section className="min-w-0 space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Lent to friends</h2>
      <p className="text-sm text-ink-muted">A suggestion counts only after you say yes.</p>
      {unnamed.length > 0 && (
        <Card className="space-y-1 px-4 py-3">
          <h3 className="text-base font-semibold">Who were these for?</h3>
          <p className="text-sm text-ink-muted">The bank doesn't name anyone, so they are in no balance yet.</p>
          <ul>
            {unnamed.map((p) => (
              <PaymentLine key={p.txn_id} payment={p} kind={friendKind(p.direction)} privacy={privacy}>
                <PaymentNote
                  asking
                  // After a save the server's answer is what the form starts from.
                  key={p.about.note}
                  payment={{ txnId: p.txn_id, direction: p.direction, about: p.about }}
                  name={`${payeeText(p.payee, privacy)}, ${formatDayMonth(p.day)}`}
                  friends={names}
                  privacy={privacy}
                  decisions={decisions}
                />
              </PaymentLine>
            ))}
          </ul>
        </Card>
      )}
      <Card>
        {open.length > 0 ? rows(open) : (
          <p className="px-4 py-3 text-sm text-ink-muted">
            No open loans. To add one, give a payment the category “Lent to a friend”, always for that payee.
          </p>
        )}
        {settled.length > 0 && (
          <details className="border-t border-rule">
            <summary className="cursor-pointer px-4 py-2 text-base">Returned in full ({settled.length})</summary>
            {rows(settled)}
          </details>
        )}
      </Card>
      {chosen && task?.task === "payments" && <FriendPayments friend={chosen} names={names} {...dialog} />}
      {chosen && task?.task === "cash" && <FriendCash friend={chosen} {...dialog} />}
    </section>
  );
};

const span = (m: Missing) =>
  m.start === m.end ? monthLabel(m.start) : `${monthLabel(m.start)} to ${monthLabel(m.end)}`;

export const Family: React.FC<{ flows: FamilyFlow[]; privacy: boolean }> = ({ flows, privacy }) => (
  <section className="min-w-0 space-y-2">
    <h2 className="text-lg font-semibold tracking-tight">Family transfers</h2>
    <p className="text-sm text-ink-muted">In this period. They are neither income nor spending.</p>
    <Card>
      {flows.length === 0 && <p className="px-4 py-3 text-sm text-ink-muted">None.</p>}
      <ul>
        {flows.map((f, i) => (
          <li key={i} className="space-y-1 border-t border-rule px-4 py-2.5 first:border-t-0">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="font-semibold">
                  {f.from_label !== null && f.from_label === f.to_label
                    ? `${f.from_label}, between own accounts`
                    : `${f.from_label ?? "Not known"} to ${f.to_label ?? "not known"}`}
                </div>
                <div className="text-sm text-ink-muted">
                  {count(f.count, "transfer")} ·{" "}
                  {f.unseen_count === 0 ? "both sides seen" : (
                    <>
                      other side not seen for {f.unseen_count}, <Rupees value={f.unseen_amount} privacy={privacy} whole />
                    </>
                  )}
                </div>
              </div>
              <span className="shrink-0 font-semibold tabular-nums">
                <Rupees value={f.amount} privacy={privacy} whole />
              </span>
            </div>
            {f.missing.length > 0 && (
              <details className="text-sm">
                <summary className="cursor-pointer py-1">What is missing</summary>
                <ul className="space-y-1 text-ink-muted">
                  {f.missing.map((m, n) => (
                    <li key={n}>
                      {m.other_account
                        ? `${m.owner_label}'s saved statements for ${span(m)} don't show it, so another account was used`
                        : `${m.owner_label}'s ${m.banks.length > 0 ? `${m.banks.join(" or ")} ` : ""}statement for ${span(m)}`}
                      : {count(m.count, "transfer")}, <Rupees value={m.amount} privacy={privacy} whole />
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </li>
        ))}
      </ul>
    </Card>
  </section>
);
