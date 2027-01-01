import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Button, IconButton, Input, Select } from "../../../components/ui";
import { Plus, X } from "../../../components/ui/icons";
import { Rupees } from "./bankShared";
import type { BankOverview } from "./bankText";
import type { Decisions } from "./useDecisions";

type Payment = Pick<components["schemas"]["BankTransactionDto"], "id" | "amount" | "category" | "direction" | "parts">;

interface Props {
  payment: Payment;
  /** Names the payment for screen readers. */
  name: string;
  data: BankOverview;
  privacy: boolean;
  decisions: Decisions;
}

interface Draft {
  key: number;
  category: string;
  /** null takes whatever the other parts leave. */
  amount: string | null;
  note: string;
}

// They say something about the whole payment, so no part can be one.
const WHOLE_ONLY = ["family_transfer", "reversed", "needs_review"];
const MOST_PARTS = 20;

/** "1,50,000.50" in paise, so that no part is off by a rounding; null when it isn't an amount. */
const paiseOf = (typed: string) => {
  const plain = typed.replace(/[₹,\s]/g, "");
  if (!/^\d{1,13}(\.\d{1,2})?$/.test(plain)) return null;
  const [rupees, paise = ""] = plain.split(".");
  return Number(rupees) * 100 + Number(paise.padEnd(2, "0"));
};
const rupeesOf = (paise: number) => `${Math.floor(paise / 100)}.${String(paise % 100).padStart(2, "0")}`;

/** What a payment was for, part by part. The last amount nobody typed is filled in with what is left. */
export const SplitForm: React.FC<Props & { onDone: () => void }> = ({ payment: t, name, data, privacy, decisions, onDone }) => {
  const options = data.categories.filter(
    (c) => !WHOLE_ONLY.includes(c.key) && (c.direction === t.direction || c.direction === "both")
  );
  const [parts, setParts] = useState<Draft[]>(() =>
    t.parts.length > 0
      ? t.parts.map((p, key) => ({ key, category: p.category, amount: p.amount, note: p.note }))
      : [
          { key: 0, category: options.some((c) => c.key === t.category) ? t.category : "", amount: "", note: "" },
          { key: 1, category: "", amount: null, note: "" },
        ]
  );
  const change = (key: number, next: Partial<Draft>) => setParts(parts.map((p) => (p.key === key ? { ...p, ...next } : p)));
  const typed = parts.map((p) => (p.amount === null ? 0 : paiseOf(p.amount)));
  const left = paiseOf(t.amount)! - typed.reduce<number>((sum, paise) => sum + (paise ?? 0), 0);
  const filled = parts.some((p) => p.amount === null);
  const amounts = parts.map((p, i) => (p.amount === null ? left : typed[i]));
  const ready = parts.every((p, i) => p.category !== "" && (amounts[i] ?? 0) > 0) && (filled || left === 0);
  return (
    <form
      aria-label={`Split ${name}`}
      className="w-full max-w-2xl space-y-2"
      onSubmit={async (e) => {
        e.preventDefault();
        const saved = await decisions.split(
          t.id,
          parts.map((p, i) => ({ category: p.category, amount: rupeesOf(amounts[i]!), note: p.note }))
        );
        if (saved) onDone();
      }}
    >
      <ul className="space-y-3 sm:space-y-2">
        {parts.map((p, i) => (
          <li key={p.key} className="grid grid-cols-[minmax(0,1fr)_7.5rem_auto] items-center gap-2 sm:grid-cols-[12rem_7.5rem_minmax(0,1fr)_auto]">
            <Select
              label={`Category of part ${i + 1}`}
              value={p.category}
              placeholder="Choose a category"
              onValueChange={(category) => change(p.key, { category })}
              options={options
                .filter((c) => c.key === p.category || !parts.some((o) => o.category === c.key))
                .map((c) => ({ value: c.key, label: c.label }))}
            />
            <Input
              aria-label={`Amount of part ${i + 1}`}
              placeholder="₹"
              inputMode="decimal"
              autoComplete="off"
              value={p.amount ?? (left > 0 ? rupeesOf(left) : "")}
              onChange={(e) => change(p.key, { amount: e.target.value })}
            />
            <Input
              aria-label={`Note on part ${i + 1}`}
              placeholder="Note, if any"
              autoComplete="off"
              maxLength={1000}
              className="col-span-2 row-start-2 sm:col-span-1 sm:row-start-auto"
              value={p.note}
              onChange={(e) => change(p.key, { note: e.target.value })}
            />
            {parts.length > 2 && (
              <IconButton label={`Remove part ${i + 1}`} size="sm" onClick={() => setParts(parts.filter((o) => o.key !== p.key))}>
                <X />
              </IconButton>
            )}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" type="submit" disabled={!ready} loading={decisions.busy}>Save split</Button>
        <Button
          size="sm" variant="ghost" disabled={parts.length >= MOST_PARTS}
          onClick={() => setParts([...parts, { key: Math.max(...parts.map((p) => p.key)) + 1, category: "", amount: filled ? "" : null, note: "" }])}
        >
          <Plus aria-hidden /> Add a part
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>Cancel</Button>
        {left !== 0 && !(filled && left > 0) && (
          <span role="status" className="text-sm text-warning">
            <Rupees value={rupeesOf(Math.abs(left))} privacy={privacy} /> {left > 0 ? "left" : "too much"}
          </span>
        )}
      </div>
    </form>
  );
};

/** The parts of a split payment, and how to change them or take them away. */
export const SplitParts: React.FC<Props> = ({ payment: t, name, data, privacy, decisions }) => {
  const [editing, setEditing] = useState(false);
  if (editing) return <SplitForm payment={t} name={name} data={data} privacy={privacy} decisions={decisions} onDone={() => setEditing(false)} />;
  return (
    <div className="max-w-lg space-y-2">
      <ul aria-label={`Parts of ${name}`}>
        {t.parts.map((p) => (
          <li key={p.category} className="flex items-start justify-between gap-3 border-t border-rule py-1.5 first:border-t-0">
            <span className="min-w-0">
              <span className="block font-semibold">{p.label}</span>
              {p.note && !privacy && <span className="block break-words text-ink-muted [overflow-wrap:anywhere]">{p.note}</span>}
            </span>
            <span className="shrink-0 font-semibold tabular-nums"><Rupees value={p.amount} privacy={privacy} /></span>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-2">
        {!privacy && <Button size="sm" aria-label={`Change split: ${name}`} onClick={() => setEditing(true)}>Change split</Button>}
        <Button size="sm" variant="ghost" disabled={decisions.busy} aria-label={`Remove split: ${name}`} onClick={() => void decisions.split(t.id, [])}>
          Remove split
        </Button>
      </div>
    </div>
  );
};
