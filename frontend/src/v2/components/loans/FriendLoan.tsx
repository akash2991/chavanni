import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Button, Dialog, Field, Input } from "../../../components/ui";
import { formatDayMonth, todayIst } from "../../../lib/istDate";
import { useLoaded } from "../../hooks/useLoaded";
import { LoadError } from "../LoadError";
import { Rupees } from "../bank/bankShared";
import { HIDDEN, payeeText } from "../bank/bankText";
import { DecisionNotice } from "../bank/DecisionNotice";
import { PaymentNote } from "../bank/PaymentNote";
import type { Decisions } from "../bank/useDecisions";
import { FindPayments, friendKind, MoreFound, PaymentLine } from "./paymentList";
import { typedNumber } from "./saving";

type Friend = components["schemas"]["BankFriendDto"];
type Payments = components["schemas"]["FriendPaymentsResponse"];

interface DialogProps {
  friend: Friend;
  privacy: boolean;
  decisions: Decisions;
  onClose: () => void;
}

/** The payments of a loan to a friend, and a search for those that name nobody or somebody else. */
export const FriendPayments: React.FC<DialogProps & { names: string[] }> = ({ friend, names, privacy, decisions, onClose }) => {
  const [find, setFind] = useState("");
  const { data, failed, retry } = useLoaded<Payments>(
    `/api/friends/${friend.id}/payments?${new URLSearchParams({ find })}`,
    // The page loads the friend again after each answer and each Undo, and this list with it.
    friend
  );
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()} title="Payments" description={`Loan to ${payeeText(friend.name, privacy)}`}>
      <div className="space-y-4">
        {failed && <LoadError title="Payments couldn't be loaded" message={failed} onRetry={retry} />}
        {data && (
          <>
            <section aria-label="Linked payments">
              <h3 className="text-base font-semibold">In this loan ({data.linked.length})</h3>
              <ul>
                {data.linked.map((p) => (
                  <PaymentLine key={p.txn_id} payment={p} kind={friendKind(p.direction)} privacy={privacy}>
                    {p.said && (
                      <>
                        <span className="text-ink-muted">You said so</span>
                        <Button size="sm" variant="link" disabled={decisions.busy} onClick={() => void decisions.linkFriend(p.txn_id, {}, "Taken off this loan.")}>
                          Not this loan
                        </Button>
                      </>
                    )}
                    <PaymentNote
                      hideFriend
                      payment={{ txnId: p.txn_id, direction: p.direction, about: p.about }}
                      name={`${payeeText(p.payee, privacy)}, ${formatDayMonth(p.day)}`}
                      friends={names}
                      privacy={privacy}
                      decisions={decisions}
                    />
                  </PaymentLine>
                ))}
              </ul>
            </section>
            <section aria-label="Find payments" className="space-y-2">
              <h3 className="text-base font-semibold">{find ? "Found" : "Payments that name nobody"}</h3>
              <FindPayments onFind={setFind} />
              {data.found.length === 0 && <p className="text-sm text-ink-muted">{find ? "No payments found." : "None."}</p>}
              <ul>
                {data.found.map((p) => (
                  <PaymentLine key={p.txn_id} payment={p} kind={friendKind(p.direction)} privacy={privacy}>
                    <Button size="sm" variant="link" disabled={decisions.busy} onClick={() => void decisions.linkFriend(p.txn_id, { friend_id: friend.id }, "Added to this loan.")}>
                      Part of this loan
                    </Button>
                  </PaymentLine>
                ))}
              </ul>
              <MoreFound shown={data.found.length} count={data.found_count} />
            </section>
          </>
        )}
        {!data && !failed && <p role="status" className="text-sm text-ink-muted">Loading…</p>}
        <DecisionNotice decisions={decisions} />
      </div>
    </Dialog>
  );
};

/** What came back in cash. The day can be unknown. */
export const FriendCash: React.FC<DialogProps> = ({ friend, privacy, decisions, onClose }) => {
  const [amount, setAmount] = useState("");
  const [day, setDay] = useState("");
  const [note, setNote] = useState("");
  const add = async () => {
    if (await decisions.addFriendCash(friend.id, { amount: typedNumber(amount), paid_on: day || null, note })) {
      setAmount("");
      setDay("");
      setNote("");
    }
  };
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()} title="Came back in cash" description={`Loan to ${payeeText(friend.name, privacy)}`}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          void add();
        }}
      >
        <p className="text-sm text-ink-muted">Only your word proves cash, so no bank balance or net worth counts it.</p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Amount (₹)">
            <Input required inputMode="decimal" autoComplete="off" value={amount} onChange={(e) => setAmount(e.target.value)} />
          </Field>
          <Field label="Date" optional description="Leave empty if you don't know it.">
            <Input type="date" max={todayIst()} value={day} onChange={(e) => setDay(e.target.value)} />
          </Field>
        </div>
        <Field label="Note" optional>
          <Input maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <div className="flex justify-end">
          <Button type="submit" variant="primary" loading={decisions.busy}>Add cash</Button>
        </div>
        {friend.cash.length > 0 && (
          <ul aria-label="Cash added" className="text-sm">
            {friend.cash.map((c) => (
              <li key={c.id} className="flex items-start justify-between gap-3 border-t border-rule py-2">
                <span className="min-w-0 break-words">
                  {c.paid_on ? formatDayMonth(c.paid_on) : "— (day not known)"}
                  {c.note && <span className="block text-ink-muted">{privacy ? HIDDEN : c.note}</span>}
                </span>
                <span className="ml-auto shrink-0 tabular-nums"><Rupees value={c.amount} privacy={privacy} /></span>
                <Button size="sm" variant="link" disabled={decisions.busy} onClick={() => void decisions.removeFriendCash(friend.id, c.id)}>
                  Remove
                </Button>
              </li>
            ))}
          </ul>
        )}
        <DecisionNotice decisions={decisions} />
      </form>
    </Dialog>
  );
};
