import React, { useEffect, useState } from "react";
import type { components } from "../../../api/schema";
import { Rupees } from "./bankShared";
import { LoadError } from "../LoadError";
import { Button, Card, cx, Input, Select } from "../../../components/ui";
import { ChevronDown } from "../../../components/ui/icons";
import { useLoaded } from "../../hooks/useLoaded";
import { formatDayMonth } from "../../../lib/istDate";
import { accountText, categoryText, count, payeeText, type BankOverview } from "./bankText";
import { PaymentDetail, type Explained, type PaymentActions } from "./PaymentDetail";
import { Pager } from "../Pager";
import { moveBetweenRows } from "./Results";

type Answer = components["schemas"]["BankTransactionsResponse"];
type Transaction = Answer["rows"][number];

type Doubts = components["schemas"]["DoubtsResponse"];
type Doubt = Doubts["payments"][string];

const PAGE_SIZE = 50;

export interface TransactionFilters {
  accountId: string;
  category: string;
  direction: "" | "in" | "out";
  min: string;
  max: string;
  matched: "" | "true" | "false";
}

export const NO_FILTERS: TransactionFilters = { accountId: "", category: "", direction: "", min: "", max: "", matched: "" };

/** "1,50,000" as the server reads it, or "" when it isn't an amount. */
const amountOf = (typed: string) => {
  const plain = typed.replace(/[₹,\s]/g, "");
  return /^\d{1,13}(\.\d{1,2})?$/.test(plain) ? plain : "";
};

const Row: React.FC<
  { row: Transaction; doubt?: Doubt; data: BankOverview; account: string; refreshToken: number; privacy: boolean } & PaymentActions
> = ({ row, doubt, data, account, refreshToken, privacy, ...actions }) => {
  const [open, setOpen] = useState(false);
  return (
    <li className="border-t border-rule first:border-t-0">
      <button
        type="button"
        data-row
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="motion-colors flex w-full items-start gap-2 px-3 py-2 text-left hover:bg-surface-hover focus-visible:outline-offset-[-2px]"
      >
        <ChevronDown aria-hidden className={cx("mt-1 size-3.5 shrink-0 text-ink-muted", !open && "-rotate-90")} />
        <span className="min-w-0 flex-1">
          <span className="block font-semibold break-words [overflow-wrap:anywhere]">{payeeText(row.payee, privacy)}</span>
          <span className="block text-sm text-ink-muted">
            <span className={cx(row.category === "needs_review" && "text-warning")}>{categoryText(data, row)}</span> · {account}
            {row.matched !== null && (row.matched ? " · Matched with its investment" : " · No investment matched")}
            {doubt && " · Not sure"}
          </span>
          {row.about.note && !privacy && !open && <span className="block truncate text-sm">Note: {row.about.note}</span>}
        </span>
        <span className="shrink-0 font-semibold tabular-nums">
          {row.direction === "in" ? "+ " : "− "}
          <Rupees value={row.amount} privacy={privacy} />
        </span>
      </button>
      {open && doubt && (
        <p className="border-t border-rule bg-surface-sunken px-4 pt-3 text-sm sm:pl-8">
          Not sure: {doubt.reason}{doubt.step && ` ${doubt.step}.`}
        </p>
      )}
      {open && <Detail id={row.id} data={data} refreshToken={refreshToken} privacy={privacy} {...actions} />}
    </li>
  );
};

const Detail: React.FC<
  { id: number; data: BankOverview; refreshToken: number; privacy: boolean } & PaymentActions
> = ({ id, refreshToken, ...rest }) => {
  const { data: payment, failed, retry } = useLoaded<Explained>(`/api/bank/transactions/${id}`, refreshToken);
  return (
    <div className="border-t border-rule bg-surface-sunken px-4 py-3 sm:pl-8">
      {failed && <LoadError title="This payment couldn't be loaded" message={failed} onRetry={retry} />}
      {!payment && !failed && <p role="status" className="text-sm text-ink-muted">Loading…</p>}
      {payment && <PaymentDetail payment={payment} {...rest} />}
    </div>
  );
};

/** Consecutive rows of one day; the server sends them newest first. */
function byDay(rows: Transaction[]): [string, Transaction[]][] {
  const days: [string, Transaction[]][] = [];
  for (const row of rows) {
    if (days.at(-1)?.[0] !== row.day) days.push([row.day, []]);
    days.at(-1)![1].push(row);
  }
  return days;
}

export const Transactions: React.FC<
  {
    data: BankOverview;
    owner: string;
    period: string;
    filters: TransactionFilters;
    onFilters: (filters: TransactionFilters) => void;
    refreshToken: number;
    privacy: boolean;
  } & PaymentActions
> = ({ data, owner, period, filters: f, onFilters, refreshToken, privacy, ...actions }) => {
  const [min, setMin] = useState(f.min);
  const [max, setMax] = useState(f.max);
  useEffect(() => {
    if (min === f.min && max === f.max) return;
    const timer = window.setTimeout(() => onFilters({ ...f, min, max }), 300);
    return () => window.clearTimeout(timer);
  }, [min, max, f, onFilters]);
  const [page, setPage] = useState({ of: "", offset: 0 });
  const accounts = data.accounts.filter((a) => !owner || a.owner_id === owner);
  const qs = new URLSearchParams({ period });
  if (owner) qs.set("owner", owner);
  // An account belongs to one person, so another choice in the header drops it.
  const accountId = accounts.some((a) => String(a.id) === f.accountId) ? f.accountId : "";
  if (accountId) qs.set("account_id", accountId);
  if (f.category) qs.set("category", f.category);
  if (f.direction) qs.set("direction", f.direction);
  if (amountOf(f.min)) qs.set("min_amount", amountOf(f.min));
  if (amountOf(f.max)) qs.set("max_amount", amountOf(f.max));
  if (f.matched) qs.set("matched", f.matched);
  // A new filter starts at the first page.
  const filter = qs.toString();
  const offset = page.of === filter ? page.offset : 0;
  qs.set("limit", String(PAGE_SIZE));
  qs.set("offset", String(offset));
  const { data: found, failed, retry } = useLoaded<Answer>(`/api/bank/transactions?${qs}`, refreshToken);
  // Loaded after the rows, which don't wait for it.
  const ids = found?.rows.map((r) => `payment=${r.id}`).join("&");
  const { data: doubts } = useLoaded<Doubts>(ids ? `/api/confidence/doubts?${ids}` : null, refreshToken);
  const names = new Map(data.accounts.map((a) => [a.id, accountText(a, privacy)]));
  const filtered = Object.values({ ...f, accountId }).some((v) => v !== "");
  const wrong = [min, max].some((v) => v.trim() !== "" && !amountOf(v));
  return (
    <div className="space-y-3">
      <div role="group" aria-label="Filters" className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        <Select
          label="Account"
          value={accountId}
          onValueChange={(next) => onFilters({ ...f, accountId: next })}
          options={[
            { value: "", label: "All accounts" },
            ...accounts.map((a) => ({ value: String(a.id), label: accountText(a, privacy) })),
          ]}
        />
        <Select
          label="Category"
          value={f.category}
          onValueChange={(next) => onFilters({ ...f, category: next })}
          options={[
            { value: "", label: "All categories" },
            ...data.categories.map((c) => ({ value: c.key, label: c.label })),
          ]}
        />
        <Select
          label="Direction"
          value={f.direction}
          onValueChange={(next) => onFilters({ ...f, direction: next })}
          options={[
            { value: "", label: "In and out" },
            { value: "in", label: "Money in" },
            { value: "out", label: "Money out" },
          ]}
        />
        <Select
          label="Investment match"
          value={f.matched}
          onValueChange={(next) => onFilters({ ...f, matched: next })}
          options={[
            { value: "", label: "Matched or not" },
            { value: "true", label: "Matched with an investment" },
            { value: "false", label: "Investment, not matched" },
          ]}
        />
        <Input aria-label="Smallest amount" placeholder="From ₹" inputMode="decimal" value={min} onChange={(e) => setMin(e.target.value)} />
        <Input aria-label="Largest amount" placeholder="Up to ₹" inputMode="decimal" value={max} onChange={(e) => setMax(e.target.value)} />
      </div>
      {wrong && <p role="alert" className="text-sm text-error">Type an amount in digits, such as 5,000.</p>}
      <div className="flex flex-wrap items-center gap-x-3 text-sm text-ink-muted">
        {found && (
          <span role="status">
            {count(found.total, "transaction")} · In <Rupees value={found.amount_in} privacy={privacy} whole /> · Out{" "}
            <Rupees value={found.amount_out} privacy={privacy} whole />, transfers and investments too
          </span>
        )}
        {filtered && (
          <Button
            variant="link"
            size="sm"
            onClick={() => {
              setMin("");
              setMax("");
              onFilters(NO_FILTERS);
            }}
          >
            Clear filters
          </Button>
        )}
      </div>
      {failed && <LoadError title="Transactions couldn't be loaded" message={failed} onRetry={retry} />}
      {!found && !failed && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {found && found.rows.length === 0 && <Card className="p-5 text-ink-muted">No transactions fit these filters.</Card>}
      <div className="space-y-3" onKeyDown={moveBetweenRows}>
      {found &&
        byDay(found.rows).map(([day, rows]) => (
          <section key={day} aria-label={formatDayMonth(day)} className="space-y-1">
            <h2 className="text-sm font-semibold text-ink-muted">{formatDayMonth(day)}</h2>
            <Card>
              <ul>
                {rows.map((row) => (
                  <Row
                    key={row.id}
                    row={row}
                    doubt={doubts?.payments[row.id]}
                    data={data}
                    account={names.get(row.account_id) ?? row.owner_label}
                    refreshToken={refreshToken}
                    privacy={privacy}
                    {...actions}
                  />
                ))}
              </ul>
            </Card>
          </section>
        ))}
      </div>
      {found && (
        <Pager
          label="Pages"
          offset={offset}
          size={PAGE_SIZE}
          total={found.total}
          back="Newer"
          forward="Older"
          onOffset={(next) => setPage({ of: filter, offset: next })}
        />
      )}
    </div>
  );
};
