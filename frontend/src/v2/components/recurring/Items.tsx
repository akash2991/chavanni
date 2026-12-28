import React, { useState } from "react";
import { formatDayMonth } from "../../../lib/istDate";
import { Button, buttonClass } from "../../../components/ui";
import { FigureCard } from "../FigureCard";
import { monthLabel, Rupees } from "../bank/bankShared";
import { count, digitsHidden } from "../bank/bankText";
import type { Decisions } from "../bank/useDecisions";
import { AnswerForm } from "./AnswerForm";
import { Mark } from "./Mark";
import { groupLabel, itemName, per, type RecurringItem, type Unit, UNIT_TEXT } from "./recurringText";

const GRID = "grid grid-cols-1 items-start gap-3 sm:grid-cols-2 xl:grid-cols-3";

export const ItemGrid: React.FC<{ children: React.ReactNode }> = ({ children }) => <div className={GRID}>{children}</div>;

const WHY: Record<string, string> = {
  too_few: "Too few payments to be sure.",
  own_account: "The same amount every month to an own account at another bank. An EMI?",
  maybe_family: "This may be family.",
  unclear: "It repeats, but nothing says what it is for.",
  old_statement: "No newer statement, so it may have ended.",
};

/** Why an insurance policy needs no more premiums, by its papers. */
const FINISHED = { matured: "matured", all_paid: "all premiums paid", last_unseen: "last premium not seen" };

const Payments: React.FC<{ item: RecurringItem; privacy: boolean }> = ({ item, privacy }) => (
  <div>
    <ul className="max-h-56 space-y-1 overflow-y-auto" tabIndex={0} aria-label={`Payments: ${itemName(item, privacy)}`}>
      {item.payments.map((p) => (
        <li key={p.txn_id} className="flex justify-between gap-3">
          <span className="min-w-0 text-ink-muted">
            {formatDayMonth(p.day)} · {p.owner_label}, {digitsHidden(p.account, privacy)}
          </span>
          <span className="shrink-0 tabular-nums"><Rupees value={p.amount} privacy={privacy} whole /></span>
        </li>
      ))}
    </ul>
    {item.payment_count > item.payments.length && (
      <p className="text-ink-muted">The newest {item.payments.length} of {item.payment_count}.</p>
    )}
  </div>
);

/** When it was paid and when it is due next. */
const Dates: React.FC<{ item: RecurringItem }> = ({ item }) => (
  <p className="text-sm text-ink-muted">
    {item.owner_label} ·{" "}
    {item.said_month ? `paid ${monthLabel(item.said_month)}` : `paid ${formatDayMonth(item.last_paid)}`}
    {item.last_owner_label !== item.owner_label && ` by ${item.last_owner_label}`}
    {item.next_expected && (item.standing === "on_time" || item.standing === "unseen") && (
      <> · next about {formatDayMonth(item.next_expected)}</>
    )}
    {item.several_a_month && " · several payments a month"}
  </p>
);

/** What is paid and how often, then what that makes of a year, or a month. */
const Cost: React.FC<{ item: RecurringItem; unit: Unit; privacy: boolean }> = ({ item, unit, privacy }) => {
  const odd = item.every === "irregular";
  const same = item.every === (unit === "year" ? "yearly" : "monthly") || (odd && unit === "year");
  const average = item.average !== null && !odd;
  return (
    <>
      <p>
        <span className="text-2xl font-semibold tabular-nums">
          <Rupees value={item.amount} privacy={privacy} whole />
        </span>{" "}
        <span className="text-sm text-ink-muted">{per(item.every)}</span>
      </p>
      {(!same || average) && (
        <p className="text-sm">
          {!same && (
            <>
              <Rupees value={unit === "year" ? item.yearly_cost : item.monthly_cost} privacy={privacy} whole /> {UNIT_TEXT[unit]}
            </>
          )}
          {average && (
            <span className="text-ink-muted">
              {!same && " · "}average, latest <Rupees value={item.latest} privacy={privacy} whole />
            </span>
          )}
        </p>
      )}
      {odd && <p className="text-sm text-ink-muted">{count(item.counted, "payment")}</p>}
    </>
  );
};

export const ItemCard: React.FC<{
  item: RecurringItem;
  unit: Unit;
  privacy: boolean;
  decisions: Decisions;
  /** Every item of its group lacks payments, so the card needn't say it. */
  seenOnly?: boolean;
  children?: React.ReactNode;
}> = ({ item, unit, privacy, decisions, seenOnly = false, children }) => {
  const [open, setOpen] = useState(false);
  const name = itemName(item, privacy);
  return (
    <FigureCard
      label={name}
      title={<span className="break-words [overflow-wrap:anywhere] text-ink">{name}</span>}
      action={<span className="text-xs">{groupLabel(item.group)}</span>}
      figure={<Cost item={item} unit={unit} privacy={privacy} />}
    >
      <Dates item={item} />
      {(!seenOnly || item.estimated) && <Mark item={seenOnly ? { ...item, standing: "stopped" } : item} privacy={privacy} />}
      {children}
      {item.group === "loan" && <a href="#loans" className={buttonClass("link", "sm")}>See on Loans →</a>}
      <Button variant="link" size="sm" aria-expanded={open} aria-label={`${open ? "Hide details" : "Details"}: ${name}`} onClick={() => setOpen(!open)}>
        {open ? "Hide details" : "Details"}
      </Button>
      {open && (
        <div className="space-y-3 border-t border-rule pt-2 text-sm">
          <p>
            {count(item.payment_count, "payment")} since{" "}
            {formatDayMonth(item.first_paid)}
          </p>
          <Payments item={item} privacy={privacy} />
          {item.id < 0 ? (
            <p>Entered by hand on the Insurance page, where it can be removed.</p>
          ) : (
            <AnswerForm
              key={`${item.group}-${item.every}`}
              txnId={item.id}
              group={item.group}
              every={item.every}
              decisions={decisions}
              canStop
            />
          )}
          {item.standing === "unseen" && (
            <Button
              size="sm"
              disabled={decisions.busy}
              onClick={() =>
                void decisions.answerRecurring(
                  { txn_id: item.id, kind: item.group, every: item.every, unseen: "ended" }, "Moved to Stopped."
                )
              }
            >
              Ended
            </Button>
          )}
        </div>
      )}
    </FigureCard>
  );
};

/** What is counted: first what has to be paid, then the rest. */
export const Items: React.FC<{ title: string; items: RecurringItem[]; unit: Unit; privacy: boolean; decisions: Decisions }> = ({
  title, items, unit, privacy, decisions,
}) =>
  items.length > 0 && (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
      <ItemGrid>
        {items.map((i) => <ItemCard key={i.id} item={i} unit={unit} privacy={privacy} decisions={decisions} />)}
      </ItemGrid>
    </section>
  );

/** What may repeat. None of it is counted until someone says so. */
export const Maybe: React.FC<{ items: RecurringItem[]; unit: Unit; privacy: boolean; decisions: Decisions }> = ({
  items, unit, privacy, decisions,
}) =>
  items.length > 0 && (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Maybe recurring</h2>
      <p className="text-sm text-ink-muted">Not counted until you say yes.</p>
      <ItemGrid>
        {items.map((i) => (
          <ItemCard key={i.id} item={i} unit={unit} privacy={privacy} decisions={decisions}>
            <p className="text-sm">{WHY[i.why]}</p>
            <div className="flex flex-wrap gap-2 py-1">
              <Button
                size="sm"
                disabled={decisions.busy}
                aria-label={`Yes, count it: ${itemName(i, privacy)} as ${groupLabel(i.group)}, ${per(i.every)}`}
                onClick={() =>
                  void decisions.answerRecurring(
                    { txn_id: i.id, kind: i.group, every: i.every }, `Counted under ${groupLabel(i.group)}.`
                  )
                }
              >
                Yes, count it
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={decisions.busy}
                aria-label={`No, not recurring: ${itemName(i, privacy)}`}
                onClick={() =>
                  void decisions.answerRecurring(
                    { txn_id: i.id, kind: "not_recurring" }, "Not counted as recurring."
                  )
                }
              >
                No
              </Button>
            </div>
          </ItemCard>
        ))}
      </ItemGrid>
    </section>
  );

const FIRST = 6;

/** What is over, or was never recurring: a short list, as none of it costs anything now. */
export const Past: React.FC<{
  title: string;
  items: RecurringItem[];
  privacy: boolean;
  action?: (item: RecurringItem) => React.ReactNode;
}> = ({ title, items, privacy, action }) => {
  const [all, setAll] = useState(false);
  if (items.length === 0) return null;
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
      <ul className="grid grid-cols-1 gap-x-6 sm:grid-cols-2">
        {(all ? items : items.slice(0, FIRST)).map((i) => (
          <li key={i.id} className="flex items-start justify-between gap-3 border-b border-rule py-2">
            <div className="min-w-0">
              <div className="break-words [overflow-wrap:anywhere]">{itemName(i, privacy)}</div>
              <div className="text-sm text-ink-muted">
                {i.owner_label} · last paid {formatDayMonth(i.last_paid)}
                {i.finished && ` · ${FINISHED[i.finished]}`}
              </div>
            </div>
            <div className="shrink-0 text-right">
              <span className="tabular-nums"><Rupees value={i.amount} privacy={privacy} whole /></span>
              <div className="text-sm text-ink-muted">{per(i.every)}</div>
              {action?.(i)}
            </div>
          </li>
        ))}
      </ul>
      {items.length > FIRST && (
        <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${items.length}`}
        </Button>
      )}
    </section>
  );
};
