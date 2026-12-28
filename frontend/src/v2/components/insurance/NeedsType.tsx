import React, { useState } from "react";
import { Button, Card, Select } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { RecordLine } from "../bank/bankShared";
import { count, payeeText } from "../bank/bankText";
import type { Decisions } from "../bank/useDecisions";
import { type InsuranceRow, type InsuranceType, TYPES, whatText } from "./insuranceText";

const TypeSelect: React.FC<{ label: string; busy: boolean; onChoose: (type: InsuranceType) => void }> = ({ label, busy, onChoose }) => (
  <div className="w-40">
    <Select<InsuranceType | "">
      label={label}
      size="sm"
      value=""
      disabled={busy}
      onValueChange={(type) => type && onChoose(type)}
      options={[{ value: "", label: "Choose a type" }, ...TYPES]}
    />
  </div>
);

const Insurer: React.FC<{ name: string; rows: InsuranceRow[]; privacy: boolean; decisions: Decisions }> = ({
  name, rows, privacy, decisions,
}) => {
  const [open, setOpen] = useState(false);
  const shown = payeeText(name, privacy);
  const paid = rows.filter((r) => r.direction === "out").length;
  const parts = [paid && count(paid, "policy", "policies"), rows.length > paid && `${count(rows.length - paid, "payment")} from them`];
  const answer = (row: InsuranceRow, type: InsuranceType, all: boolean) =>
    void decisions.answerInsurance(
      { txn_id: row.txn_id!, type, all_of_payee: all }, `${TYPES.find((t) => t.value === type)!.label}: ${all ? `everything with ${shown}` : "saved for this one"}.`
    );
  return (
    <li className="space-y-2 border-t border-rule py-2 first:border-t-0">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="font-semibold">{shown}</div>
          <div className="text-sm text-ink-muted">{parts.filter(Boolean).join(", ")}</div>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span>All of it is</span>
          <TypeSelect label={`Everything with ${shown} is`} busy={decisions.busy} onChoose={(type) => answer(rows[0], type, true)} />
          <Button size="sm" variant="ghost" aria-expanded={open} aria-label={`${open ? "Hide" : "One at a time"}: ${shown}`} onClick={() => setOpen(!open)}>
            {open ? "Hide" : "One at a time"}
          </Button>
        </div>
      </div>
      {open && (
        <ul className="space-y-2 pl-3 text-sm">
          {rows.map((r) => (
            <li key={r.txn_id} className="grid gap-1 border-t border-rule pt-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:gap-4">
              <RecordLine day={r.day} text={whatText(r)} detail={r.owner_label} amount={r.amount} privacy={privacy} />
              <TypeSelect label={`Type of ${whatText(r)}, ${formatDayMonth(r.day)}, ${r.owner_label}`} busy={decisions.busy} onChoose={(type) => answer(r, type, false)} />
            </li>
          ))}
        </ul>
      )}
    </li>
  );
};

/** Payments whose insurer sells more than one kind of cover, by insurer. */
export const NeedsType: React.FC<{ rows: InsuranceRow[]; privacy: boolean; decisions: Decisions }> = ({ rows, privacy, decisions }) => {
  const insurers = new Map<string, InsuranceRow[]>();
  // A premium entered by hand always has a type.
  for (const r of rows) insurers.set(r.insurer, [...(insurers.get(r.insurer) ?? []), r]);
  if (rows.length === 0) return null;
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Needs a type</h2>
      <Card className="px-4 py-2">
        <p className="text-sm text-ink-muted">These insurers sell more than one kind of cover, or the bank cut their name.</p>
        <ul>
          {[...insurers].map(([name, own]) => <Insurer key={name} name={name} rows={own} privacy={privacy} decisions={decisions} />)}
        </ul>
      </Card>
    </section>
  );
};
