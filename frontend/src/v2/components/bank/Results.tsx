import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Rupees } from "../../../components/bank/bankShared";
import { Card, cx } from "../../../components/ui";
import { ChevronDown } from "../../../components/ui/icons";
import { formatDayMonth } from "../../../lib/istDate";
import { count, digitsHidden, payeeText, type BankOverview } from "./bankText";
import { PaidFor, PaymentDetail, type PaymentActions } from "./PaymentDetail";

type Result = components["schemas"]["BankFoundDto"];
type Common = { data: BankOverview; privacy: boolean } & PaymentActions;

/** Moves the keyboard to a row of the list. False when there is no such row. */
export function focusRow(list: HTMLElement | null, index: number): boolean {
  const row = list?.querySelectorAll<HTMLElement>("[data-row]")[index];
  row?.focus();
  return row !== undefined;
}

/** Up and down go from row to row; everything else is left to the browser. */
export function moveBetweenRows(e: React.KeyboardEvent<HTMLElement>): void {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const rows = [...e.currentTarget.querySelectorAll<HTMLElement>("[data-row]")];
  const at = rows.indexOf(e.target as HTMLElement);
  if (at < 0) return;
  e.preventDefault();
  rows[at + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
}

const rowClass =
  "motion-colors flex w-full items-start gap-2 px-3 py-1 text-left hover:bg-surface-hover focus-visible:outline-offset-[-2px]";

const Arrow: React.FC<{ open: boolean }> = ({ open }) => (
  <ChevronDown aria-hidden className={cx("mt-1 size-3.5 shrink-0 text-ink-muted", !open && "-rotate-90")} />
);

const Typed: React.FC<{ pieces: Result["matched_text"] }> = ({ pieces }) => (
  <>
    {pieces.map((p, i) =>
      p.hit ? <mark key={i} className="rounded-item bg-highlight-soft text-ink">{p.text}</mark> : (
        // On a phone the line starts at what was typed, or it would be cut off before it.
        <span key={i} className={i === 0 ? "hidden md:inline" : undefined}>{p.text}</span>
      )
    )}
  </>
);

const Row: React.FC<{ result: Result; startOpen: boolean; inGroup?: boolean } & Common> = ({
  result: r, startOpen, inGroup = false, data, privacy, ...actions
}) => {
  const [open, setOpen] = useState(startOpen);
  const t = r.transaction;
  // A record without a payment is named after its investment, which every screen shows.
  const name = t ? payeeText(r.payee, privacy) : r.payee;
  const category = t && (data.categories.find((c) => c.key === t.category)?.label ?? t.category);
  const typed = !privacy && r.matched_text.length > 0;
  return (
    <li className="border-t border-rule first:border-t-0">
      <button type="button" data-row aria-expanded={open} onClick={() => setOpen(!open)} className={rowClass}>
        <Arrow open={open} />
        <span className="hidden w-24 shrink-0 text-sm tabular-nums sm:block">{formatDayMonth(r.day)}</span>
        <span className="grid min-w-0 flex-1 md:grid-cols-2 md:gap-x-4">
          <span className="min-w-0">
            <span className="block truncate font-semibold">{name}</span>
            {/* On a phone this line runs on under the amount, so the matched text has room. */}
            <span className="block truncate text-sm text-ink-muted max-sm:-mr-24">
              <span className="sm:hidden">{formatDayMonth(r.day)} · </span>
              <span className="md:hidden">{category ?? "No payment"}{typed && " · "}</span>
              {typed && <Typed pieces={r.matched_text} />}
            </span>
          </span>
          <span className="hidden min-w-0 md:block">
            <span className={cx("block truncate text-sm", !r.explained && "text-warning")}>{digitsHidden(r.title, privacy)}</span>
            <span className="block truncate text-sm text-ink-muted">
              {r.owner_label}, {digitsHidden(r.account, privacy)}
            </span>
          </span>
        </span>
        <span className="min-w-24 shrink-0 text-right font-semibold tabular-nums sm:w-36">
          <span className="sr-only">{r.direction === "in" ? "Money in " : "Money out "}</span>
          <span aria-hidden>{r.direction === "in" ? "+ " : "− "}</span>
          <Rupees value={r.amount} privacy={privacy} />
        </span>
      </button>
      {open && (
        <div className="space-y-2 border-t border-rule bg-surface-sunken px-4 py-3 sm:pl-8">
          <p className="text-sm text-ink-muted">
            {name} · {r.owner_label}, {digitsHidden(r.account, privacy)}
          </p>
          <PaymentDetail payment={r} data={data} privacy={privacy} listedAbove={inGroup} {...actions} />
        </div>
      )}
    </li>
  );
};

/** Payments that share their investments: the explanation once, then a line for each. */
const Group: React.FC<{ rows: Result[] } & Common> = ({ rows, ...common }) => {
  const [open, setOpen] = useState(false);
  const share = rows[0].share!;
  const { privacy, onOpenHolding } = common;
  return (
    <li className="border-t border-rule first:border-t-0">
      <button type="button" data-row aria-expanded={open} onClick={() => setOpen(!open)} className={cx(rowClass, "bg-surface-sunken")}>
        <Arrow open={open} />
        <span className="min-w-0 flex-1 py-0.5 text-sm">
          {share.payments} payments, <Rupees value={share.amount} privacy={privacy} /> in total,{" "}
          {rows[0].direction === "in" ? "from" : "paid for"} {count(share.investments, "investment")}
          {share.one_of && ", each for one of them"}
          {rows.length < share.payments && ` (${rows.length} found here)`}
        </span>
      </button>
      {open && (
        <div className="border-t border-rule px-4 py-3 text-sm sm:pl-8">
          <PaidFor payment={rows[0]} privacy={privacy} onOpenHolding={onOpenHolding} />
        </div>
      )}
      <ul className="ml-3 border-l-2 border-t border-l-accent border-t-rule">
        {rows.map((r) => (
          <Row key={r.transaction!.id} result={r} startOpen={false} inGroup {...common} />
        ))}
      </ul>
    </li>
  );
};

/** The rows in order, with those of one group brought together where its first one is. */
function gathered(rows: Result[]): Result[][] {
  const groups = new Map<string, Result[]>();
  return rows.flatMap((r) => {
    const found = r.share && groups.get(r.share.id);
    if (found) {
      found.push(r);
      return [];
    }
    const group = [r];
    if (r.share) groups.set(r.share.id, group);
    return [group];
  });
}

/** What was found, as a spreadsheet shows it: one line for each bank row, newest first. */
export const Results: React.FC<{ rows: Result[] } & Common> = ({ rows, ...common }) => {
  const list = (found: Result[]) => (
    <Card>
      <ul>
        {gathered(found).map((group, i) =>
          group.length > 1 ? (
            <Group key={group[0].share!.id} rows={group} {...common} />
          ) : (
            <Row key={group[0].transaction?.id ?? `record-${i}`} result={group[0]} startOpen={rows.length === 1} {...common} />
          )
        )}
      </ul>
    </Card>
  );
  const whole = rows.filter((r) => r.how !== "part");
  const part = rows.filter((r) => r.how === "part");
  return (
    <div className="space-y-2" onKeyDown={moveBetweenRows}>
      {whole.length > 0 && list(whole)}
      {whole.length > 0 && part.length > 0 && (
        <p className="pt-1 text-sm text-ink-muted">Also found inside a longer number:</p>
      )}
      {part.length > 0 && list(part)}
    </div>
  );
};
