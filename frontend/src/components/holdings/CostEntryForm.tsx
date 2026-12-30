import React, { useEffect, useRef, useState } from "react";
import type { components } from "../../api/schema";
import { derivedPriceHint, rupeesInput, type EventEditPayload } from "../../lib/eventEdit";
import { currencySymbol } from "../../lib/manualEntry";
import { makeSaveKey } from "../../lib/saveKey";
import { ACQUIRED_ON_EVENT_TYPES } from "../../lib/holdingsPanel";
import { accountNameWithOwner } from "../../lib/pan";
import { Money } from "../money/Money";
import { Button, Callout, Field, Input } from "../ui";

type RecentEventDto = components["schemas"]["RecentEventDto"];

interface CostEntryFormProps {
  event: RecentEventDto;
  busy: boolean;
  privacy: boolean;
  onSubmit: (payload: EventEditPayload) => Promise<void>;
  onCancel: () => void;
}

/**
 * Lets the user enter what they paid and when, for units a statement listed without either.
 * Saves through the append-only event edit (a reversal plus a corrected row).
 */
export const CostEntryForm: React.FC<CostEntryFormProps> = ({ event, busy, privacy, onSubmit, onCancel }) => {
  const dateField = ACQUIRED_ON_EVENT_TYPES.has(event.event_type);
  const [cost, setCost] = useState(event.cost_known ? event.amount : "");
  const [charges, setCharges] = useState(event.cost_known ? event.fees : "0");
  const [acquiredOn, setAcquiredOn] = useState(event.acquired_on || "");
  const [err, setErr] = useState<string | null>(null);
  const [saveKey] = useState(() => makeSaveKey());
  const units = Number.isFinite(Number(event.quantity)) ? Number(event.quantity).toLocaleString("en-IN", { maximumFractionDigits: 4 }) : event.quantity;
  const formRef = useRef<HTMLFormElement | null>(null);
  // The link that opens this form can be far above it.
  useEffect(() => {
    formRef.current?.scrollIntoView?.({ block: "center" });
    formRef.current?.querySelector("input")?.focus({ preventScroll: true });
  }, []);
  const costHint = derivedPriceHint(cost, event.quantity, event.currency);
  const suggested = event.gift_cost_suggestion;
  const sym = currencySymbol(event.currency);
  return (
    <form
      ref={formRef}
      noValidate
      onSubmit={async (e) => {
        e.preventDefault();
        setErr(null);
        const payload: EventEditPayload = {};
        if (cost.trim()) {
          payload.amount = rupeesInput(cost);
          payload.fees = rupeesInput(charges.trim() ? charges : "0");
          payload.cost_known = true;
        }
        if (dateField && acquiredOn) payload.acquired_on = acquiredOn;
        if (Object.keys(payload).length === 0) {
          setErr("Enter the cost, the purchase date, or both.");
          return;
        }
        payload.save_key = saveKey;
        try {
          await onSubmit(payload);
        } catch (ex) {
          setErr(ex instanceof Error ? ex.message : "Failed to save cost and date");
        }
      }}
      className="p-2.5 rounded-box border border-warning/60 bg-surface space-y-2 text-sm"
    >
      <div className="font-semibold">Enter cost &amp; purchase date</div>
      <p className="text-sm text-ink-muted leading-snug">
        For the {units} units recorded on {event.trade_date} ({event.account_label}). Use the total you paid
        for all of them, from your contract notes or broker statement.
        {" "}Leave a field empty if you don't know it yet.
      </p>
      {suggested && (
        <Callout
          title="Was this a gift?"
          action={
            <Button
              size="sm"
              onClick={() => {
                setCost(suggested.amount);
                setCharges(suggested.fees);
                setAcquiredOn(suggested.acquired_on);
              }}
            >
              Use these
            </Button>
          }
        >
          {accountNameWithOwner(suggested.giver_account_label, suggested.giver_pan)} sent these units on{" "}
          {suggested.transfer_date}. They cost{" "}
          <Money value={suggested.amount} privacy={privacy} decimals={2} />
          {Number(suggested.fees) > 0 && (
            <>
              {" "}plus <Money value={suggested.fees} privacy={privacy} decimals={2} /> charges
            </>
          )}{" "}
          on {suggested.acquired_on}. A gift keeps that cost and date. If you paid for the units, enter what
          you paid.
        </Callout>
      )}
      {err && (
        <Callout tone="error">{err}</Callout>
      )}
      <div className={`grid gap-1.5 ${dateField ? "grid-cols-1 sm:grid-cols-3" : "grid-cols-2"}`}>
        {dateField && (
          <Field label="Purchase date">
            <Input size="sm" type="date" value={acquiredOn} onChange={(e) => setAcquiredOn(e.target.value)} />
          </Field>
        )}
        <Field label={`Total cost (${sym})`}>
          <Input
            size="sm"
            type="text"
            inputMode="decimal"
            placeholder={sym === "$" ? "e.g. 1500.00" : "e.g. 15000.00"}
            value={cost}
            onChange={(e) => setCost(e.target.value)}
          />
        </Field>
        <Field label={`Charges (${sym})`}>
          <Input size="sm" type="text" inputMode="decimal" value={charges} onChange={(e) => setCharges(e.target.value)} />
        </Field>
      </div>
      {costHint && (
        <p className="text-xs text-ink-muted" aria-live="polite">
          {costHint}
        </p>
      )}
      <div className="flex items-center gap-2">
        <Button type="submit" variant="primary" size="sm" disabled={busy}>
          {busy ? "Saving…" : "Save cost & date"}
        </Button>
        <Button size="sm" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
};
