import React, { useState } from "react";
import { Button, Field, Input } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { Rupees } from "../bank/bankShared";
import type { Decisions } from "../bank/useDecisions";
import { ItemCard, ItemGrid } from "./Items";
import { costIn, itemName, type Recurring, type RecurringItem, type Unit, UNIT_TEXT } from "./recurringText";

const StillPaying: React.FC<{ item: RecurringItem; decisions: Decisions; onClose: () => void }> = ({
  item, decisions, onClose,
}) => {
  const [amount, setAmount] = useState("");
  const [month, setMonth] = useState("");
  return (
    <form
      className="space-y-2 py-1"
      onSubmit={(e) => {
        e.preventDefault();
        void decisions.answerRecurring(
          {
            txn_id: item.id, kind: item.group, every: item.every, unseen: "paying",
            amount: amount.replace(/[₹,\s]/g, "") || null, paid_month: month,
          },
          "Counted. It isn't seen in the bank."
        );
      }}
    >
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <Field label="Last amount (₹)" description="Optional">
          <Input value={amount} inputMode="decimal" autoComplete="off" autoFocus onChange={(e) => setAmount(e.target.value)} />
        </Field>
        <Field label="Month paid" description="Optional">
          <Input type="month" value={month} placeholder="2026-01" onChange={(e) => setMonth(e.target.value)} />
        </Field>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" type="submit" loading={decisions.busy}>Count it</Button>
        <Button size="sm" variant="ghost" onClick={onClose}>Cancel</Button>
      </div>
    </form>
  );
};

const Card: React.FC<{ item: RecurringItem; unit: Unit; privacy: boolean; decisions: Decisions }> = ({
  item, unit, privacy, decisions,
}) => {
  const [asking, setAsking] = useState(false);
  const name = itemName(item, privacy);
  return (
    <ItemCard item={item} unit={unit} privacy={privacy} decisions={decisions} seenOnly>
      {asking ? (
        <StillPaying item={item} decisions={decisions} onClose={() => setAsking(false)} />
      ) : (
        <div className="flex flex-wrap gap-2 py-1">
          <Button size="sm" disabled={decisions.busy} aria-label={`Still paying: ${name}, last seen ${formatDayMonth(item.last_paid)}`} onClick={() => setAsking(true)}>
            Still paying
          </Button>
          <Button
            size="sm"
            variant="ghost"
            disabled={decisions.busy}
            aria-label={`Ended: ${name}, last seen ${formatDayMonth(item.last_paid)}`}
            onClick={() =>
              void decisions.answerRecurring(
                { txn_id: item.id, kind: item.group, every: item.every, unseen: "ended" }, "Moved to Stopped."
              )
            }
          >
            Ended
          </Button>
        </div>
      )}
    </ItemCard>
  );
};

/** Yearly ones the bank stopped showing, for someone who pays card bills. Not counted until answered. */
export const ByCard: React.FC<{ data: Recurring; unit: Unit; privacy: boolean; decisions: Decisions }> = ({
  data, unit, privacy, decisions,
}) =>
  data.by_card_cost && (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">May be paid by card</h2>
      <p className="text-sm text-ink-muted">
        Not seen in the bank this time, so not counted: <Rupees value={costIn(data.by_card_cost, unit)} privacy={privacy} whole />{" "}
        {UNIT_TEXT[unit]}.
      </p>
      <ItemGrid>
        {data.by_card.map((i) => <Card key={i.id} item={i} unit={unit} privacy={privacy} decisions={decisions} />)}
      </ItemGrid>
    </section>
  );
