import React from "react";
import { Button, Field, IconButton, Input } from "../../../components/ui";
import { X } from "../../../components/ui/icons";
import { todayIst } from "../../../lib/istDate";
import { typedNumber } from "./saving";
import type { Loan } from "./loanText";

export interface RateRow {
  since: string;
  rate: string;
}

/** What is saved: one rate, or each rate from its day once it changed. */
export const ratesToSave = (first: string, start: string, changes: RateRow[]) => {
  const typed = typedNumber(first);
  const given = changes.filter((c) => c.since || c.rate).map((c) => ({ since: c.since, rate: typedNumber(c.rate) }));
  if (given.length === 0) return { rate: typed || null, rates: [] };
  return { rate: null, rates: [...(typed ? [{ since: start, rate: typed }] : []), ...given] };
};

/** The rate the loan began with, and the later ones. A loan can have only later ones, when the first isn't known. */
export const ratesOf = (loan: Loan | null): { first: string; changes: RateRow[] } => {
  if (!loan || loan.rates.length === 0) return { first: loan?.rate ?? "", changes: [] };
  const [one, ...rest] = loan.rates;
  return one.since === loan.start_date ? { first: one.rate, changes: rest } : { first: "", changes: loan.rates };
};

/** The rates a floating loan changed to, each with its day. */
export const RateFields: React.FC<{ from: string; rows: RateRow[]; onChange: (rows: RateRow[]) => void }> = ({ from, rows, onChange }) => {
  const set = (at: number, next: Partial<RateRow>) => onChange(rows.map((r, i) => (i === at ? { ...r, ...next } : r)));
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-semibold">Changes of the interest rate</legend>
      {rows.map((r, i) => (
        <div key={i} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-end gap-2">
          <Field label={`From, change ${i + 1}`}>
            <Input required type="date" min={from || undefined} max={todayIst()} value={r.since} onChange={(e) => set(i, { since: e.target.value })} />
          </Field>
          <Field label={`New rate, %, change ${i + 1}`}>
            <Input required inputMode="decimal" value={r.rate} onChange={(e) => set(i, { rate: e.target.value })} />
          </Field>
          <IconButton label={`Remove change ${i + 1}`} onClick={() => onChange(rows.filter((_, at) => at !== i))}>
            <X />
          </IconButton>
        </div>
      ))}
      <Button size="sm" onClick={() => onChange([...rows, { since: "", rate: "" }])}>Add a change</Button>
    </fieldset>
  );
};
