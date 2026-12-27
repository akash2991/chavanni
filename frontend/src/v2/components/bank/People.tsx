import React from "react";
import { monthLabel, Rupees } from "../../../components/bank/bankShared";
import { Badge, Button, Card } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { count, payeeText, type BankOverview } from "./bankText";
import type { Decisions } from "./useDecisions";

type Friend = BankOverview["friends"][number];
type FamilyFlow = BankOverview["family"][number];
type Missing = FamilyFlow["missing"][number];

const FriendRow: React.FC<{ friend: Friend; privacy: boolean; decisions: Decisions }> = ({
  friend: f, privacy, decisions,
}) => {
  const open = Number(f.open_balance);
  const name = payeeText(f.name, privacy);
  return (
    <li className="space-y-1 border-t border-rule px-4 py-2.5 first:border-t-0">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-semibold break-words">{name}</div>
          <div className="text-sm text-ink-muted">
            Paid <Rupees value={f.lent} privacy={privacy} whole /> · Got back{" "}
            <Rupees value={f.returned} privacy={privacy} whole /> · Last on {formatDayMonth(f.last_day)}
          </div>
        </div>
        <div className="shrink-0 text-right">
          <div className="font-semibold tabular-nums">
            <Rupees value={f.open_balance.replace("-", "")} privacy={privacy} whole />
          </div>
          <div className="text-xs text-ink-muted">
            {open > 0 ? "They owe you" : open < 0 ? "You owe them" : "Settled"}
          </div>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {!f.confirmed && (
          <>
            <Badge tone="warning">Suggestion</Badge>
            <span className="text-sm text-ink-muted">{f.why}</span>
            <Button size="sm" disabled={decisions.busy} aria-label={`Yes, a loan: ${name}`} onClick={() => void decisions.answerLoan(f.txn_id, true)}>
              Yes, a loan
            </Button>
          </>
        )}
        <Button size="sm" variant="ghost" disabled={decisions.busy} aria-label={`Not a loan: ${name}`} onClick={() => void decisions.answerLoan(f.txn_id, false)}>
          Not a loan
        </Button>
      </div>
    </li>
  );
};

export const Friends: React.FC<{ friends: Friend[]; privacy: boolean; decisions: Decisions }> = ({
  friends, privacy, decisions,
}) => {
  const settled = friends.filter((f) => f.confirmed && Number(f.open_balance) === 0);
  const open = friends.filter((f) => !settled.includes(f));
  const rows = (list: Friend[]) => (
    <ul>
      {list.map((f) => (
        <FriendRow key={f.txn_id} friend={f} privacy={privacy} decisions={decisions} />
      ))}
    </ul>
  );
  return (
    <section className="min-w-0 space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Friends and loans</h2>
      <p className="text-sm text-ink-muted">Over all months and accounts. A suggestion counts only after you say yes.</p>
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
