import React, { useEffect, useState } from "react";
import type { components } from "../../api/schema";
import { useLoaded } from "../../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { LoadError } from "../common/LoadError";
import { Button, Callout, Card, Dialog, Field, Input, Select } from "../ui";
import { Search } from "../ui/icons";
import {
  errorText,
  postJson,
  Rupees,
  scopeQuery,
  type BankOverview,
  type BankScope,
  type BankTransaction,
} from "./bankShared";

type Transactions = components["schemas"]["BankTransactionsResponse"];

const PAGE_SIZE = 50;
const AUTOMATIC = "automatic";

export const CategoryDialog: React.FC<{
  row: BankTransaction;
  data: BankOverview;
  onClose: () => void;
  onSaved: () => void;
}> = ({ row, data, onClose, onSaved }) => {
  const [category, setCategory] = useState(row.source === "auto" ? "" : row.category);
  const [member, setMember] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async (send: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await send();
      onSaved();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };
  const saveCategory = (all: boolean) =>
    save(() =>
      postJson(`/api/bank/transactions/${row.id}/category`, {
        category: category === AUTOMATIC ? null : category,
        apply_to_payee: all,
      })
    );
  const options = data.categories.filter(
    (c) => c.key !== "needs_review" && (c.direction === row.direction || c.direction === "both")
  );
  const direction = row.direction === "in" ? "from" : "to";
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title="Change category"
      description={`${row.payee} · ${formatDayMonth(row.day)}`}
      footer={
        <>
          {row.has_payee && row.payee_count > 1 && (
            <Button disabled={!category || busy} onClick={() => void saveCategory(true)}>
              Apply to all {row.payee_count} {direction} this payee
            </Button>
          )}
          <Button
            variant="primary"
            disabled={!category || busy}
            onClick={() => void saveCategory(false)}
          >
            Save this one
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label="Category" description={`Now: ${row.reason}`}>
          <Select
            value={category}
            onValueChange={setCategory}
            placeholder="Choose a category"
            options={[
              { value: AUTOMATIC, label: "Automatic" },
              ...options.map((c) => ({ value: c.key, label: c.label })),
            ]}
          />
        </Field>
        {row.has_payee && (
          <Field
            label="Or is this someone in your family?"
            description="Everything to and from this name then counts as a family transfer."
          >
            <div className="flex gap-2">
              <Select
                value={member}
                onValueChange={setMember}
                placeholder="Choose a person"
                className="min-w-0 flex-1"
                options={data.owners.map((o) => ({ value: o.id, label: o.label }))}
              />
              <Button
                disabled={!member || busy}
                onClick={() =>
                  void save(() =>
                    postJson("/api/bank/family-names", { txn_id: row.id, owner_id: member })
                  )
                }
              >
                Save
              </Button>
            </div>
          </Field>
        )}
        {error && <Callout tone="error">{error}</Callout>}
      </div>
    </Dialog>
  );
};

const Row: React.FC<{
  row: BankTransaction;
  label: string;
  account: string;
  privacy: boolean;
  onEdit: () => void;
}> = ({ row, label, account, privacy, onEdit }) => (
  <li className="border-t border-rule px-3 py-2.5 first:border-t-0">
    <div className="flex items-start justify-between gap-3">
      <div className="min-w-0">
        <div className="font-semibold break-words [overflow-wrap:anywhere]">{row.payee}</div>
        <div className="text-xs text-ink-muted">
          {formatDayMonth(row.day)} · {account}
        </div>
      </div>
      <div className="shrink-0 text-right font-semibold">
        {row.direction === "in" ? "+ " : "− "}
        <Rupees value={row.amount} privacy={privacy} />
      </div>
    </div>
    <div className="flex flex-wrap items-center gap-x-2 text-sm">
      <Button
        variant="link"
        size="sm"
        aria-label={`Change category of ${row.payee}, now ${label}`}
        onClick={onEdit}
      >
        {label}
      </Button>
      <span className="text-xs text-ink-muted">{row.reason}</span>
    </div>
    {row.narration !== row.payee && (
      <details className="text-xs text-ink-muted">
        <summary className="cursor-pointer">Bank&apos;s text</summary>
        <p className="mt-0.5 break-words [overflow-wrap:anywhere]">{row.narration}</p>
      </details>
    )}
  </li>
);

/** Transactions with search and categories; `review` shows only what needs a person, largest first. */
export const BankTransactionsTab: React.FC<{
  data: BankOverview;
  scope: BankScope;
  review?: boolean;
  category?: string;
  onCategory?: (category: string) => void;
  refreshToken: number;
  privacy: boolean;
  onChanged: () => void;
}> = ({
  data,
  scope,
  review = false,
  category = "",
  onCategory,
  refreshToken,
  privacy,
  onChanged,
}) => {
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState({ of: "", offset: 0 });
  const [editing, setEditing] = useState<BankTransaction | null>(null);
  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(typed.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [typed]);
  const qs = scopeQuery(scope);
  if (review) qs.set("largest_first", "true");
  const chosen = review ? "needs_review" : category;
  if (chosen) qs.set("category", chosen);
  if (search) qs.set("search", search);
  // A new filter starts at the first page.
  const filter = qs.toString();
  const offset = page.of === filter ? page.offset : 0;
  qs.set("limit", String(PAGE_SIZE));
  qs.set("offset", String(offset));
  const { data: found, failed, retry } = useLoaded<Transactions>(
    `/api/bank/transactions?${qs}`,
    refreshToken
  );
  const labels = new Map(data.categories.map((c) => [c.key, c.label]));
  const accounts = new Map(
    data.accounts.map((a) => [a.id, `${a.owner_label}, ${a.bank} ••${a.last4}`])
  );
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="w-full sm:max-w-xs">
          <Input
            aria-label="Filter this list"
            placeholder="Filter by name, text or amount"
            value={typed}
            icon={<Search />}
            onChange={(e) => setTyped(e.target.value)}
          />
        </div>
        {!review && onCategory && (
          <Select
            label="Category"
            className="sm:w-56"
            value={category}
            onValueChange={onCategory}
            options={[
              { value: "", label: "All categories" },
              ...data.categories.map((c) => ({ value: c.key, label: c.label })),
            ]}
          />
        )}
      </div>
      {review && (
        <p className="text-sm text-ink-muted">
          Chavanni doesn&apos;t guess what a payment of{" "}
          <Rupees value={data.small_amount_limit} privacy={false} whole /> or more was for. Choose a
          category, and it can remember the payee.
        </p>
      )}
      {failed && (
        <LoadError title="Transactions couldn't be loaded" message={failed} onRetry={retry} />
      )}
      {found && (
        <p className="text-sm text-ink-muted" role="status">
          {found.total} {found.total === 1 ? "transaction" : "transactions"} · In{" "}
          <Rupees value={found.amount_in} privacy={privacy} whole /> · Out{" "}
          <Rupees value={found.amount_out} privacy={privacy} whole />
        </p>
      )}
      {!found && !failed && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {found && found.rows.length > 0 && (
        <Card>
          <ul aria-label="Transactions">
            {found.rows.map((row) => (
              <Row
                key={row.id}
                row={row}
                label={labels.get(row.category) ?? row.category}
                account={accounts.get(row.account_id) ?? row.owner_label}
                privacy={privacy}
                onEdit={() => setEditing(row)}
              />
            ))}
          </ul>
        </Card>
      )}
      {found && found.rows.length === 0 && (
        <Card className="p-5 text-ink-muted">
          {review ? "Nothing needs review here." : "No transactions match these filters."}
        </Card>
      )}
      {found && found.total > PAGE_SIZE && (
        <div className="flex flex-wrap items-center gap-2 text-sm text-ink-muted">
          <Button
            size="sm"
            disabled={offset === 0}
            onClick={() => setPage({ of: filter, offset: offset - PAGE_SIZE })}
          >
            Previous
          </Button>
          <Button
            size="sm"
            disabled={offset + PAGE_SIZE >= found.total}
            onClick={() => setPage({ of: filter, offset: offset + PAGE_SIZE })}
          >
            Next
          </Button>
          <span>
            {offset + 1}–{Math.min(offset + PAGE_SIZE, found.total)} of {found.total}
          </span>
        </div>
      )}
      {editing && (
        <CategoryDialog
          row={editing}
          data={data}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            onChanged();
          }}
        />
      )}
    </div>
  );
};
