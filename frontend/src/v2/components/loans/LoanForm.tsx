import React, { useState } from "react";
import { Button, ConfirmDialog, Dialog, Field, Input, NativeSelect, Textarea } from "../../../components/ui";
import { apiJson } from "../../../lib/api";
import { formatDayMonth, todayIst } from "../../../lib/istDate";
import { postJson, Rupees } from "../bank/bankShared";
import { KINDS, type Loan, type Loans } from "./loanText";
import { FormEnd, givenShares, ShareFields, sharesOf, typedNumber, useSaving } from "./saving";

const orNull = (text: string) => typedNumber(text) || null;

/** Adds a loan, or changes what was said about one. */
export const LoanForm: React.FC<{
  data: Loans;
  loan: Loan | null;
  /** The person chosen in the header, who most likely borrowed it. */
  panId: string;
  onClose: () => void;
  onSaved: () => void;
}> = ({ data, loan, panId, onClose, onSaved }) => {
  const [form, setForm] = useState({
    lender: loan?.lender ?? "",
    lender_id: loan?.lender_id ?? "",
    kind: loan?.kind ?? "home",
    amount: loan?.amount ?? "",
    start_date: loan?.start_date ?? "",
    rate: loan?.rate ?? "",
    term_months: loan?.term_months?.toString() ?? "",
    emi: loan?.emi ?? "",
    property_id: loan?.property_id?.toString() ?? "",
    note: loan?.note ?? "",
    closed_on: loan?.closed_on ?? "",
  });
  const first = panId || data.people[0]?.pan_id;
  const [shares, setShares] = useState(() => (loan ? sharesOf(loan.borrowers) : first ? { [first]: "100" } : {}));
  const [removing, setRemoving] = useState(false);
  const { busy, error, save } = useSaving(onSaved);
  const set =
    (name: keyof typeof form) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
      setForm((f) => ({ ...f, [name]: e.target.value }));
  const lenderHere = form.kind === "family" && data.people.find((p) => p.pan_id === form.lender_id);
  const listed = data.properties.some((p) => String(p.instrument_id) === form.property_id);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const months = typedNumber(form.term_months);
    const body = {
      ...form,
      lender: lenderHere ? lenderHere.label : form.lender,
      lender_id: lenderHere ? lenderHere.pan_id : null,
      amount: orNull(form.amount),
      rate: orNull(form.rate),
      term_months: months ? Number(months) : null,
      emi: orNull(form.emi),
      property_id: form.property_id ? Number(form.property_id) : null,
      closed_on: form.closed_on || null,
      borrowers: givenShares(shares),
    };
    void save(() =>
      loan
        ? apiJson(`/api/loans/${loan.id}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          })
        : postJson("/api/loans", body)
    );
  };

  if (removing && loan) {
    return (
      <ConfirmDialog
        open
        onOpenChange={setRemoving}
        title="Delete this loan?"
        description="Its balances and payment links are deleted too. The bank payments stay. This can't be undone."
        error={error}
        confirmLabel="Delete loan"
        tone="danger"
        busy={busy}
        onConfirm={() => void save(() => apiJson(`/api/loans/${loan.id}`, { method: "DELETE" }))}
      />
    );
  }
  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()} title={loan ? "Edit loan" : "Add a loan"}>
      <form onSubmit={submit} className="space-y-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Kind">
            <NativeSelect fullWidth value={form.kind} onChange={set("kind")}>
              {Object.entries(KINDS).map(([id, label]) => (
                <option key={id} value={id}>{label}</option>
              ))}
            </NativeSelect>
          </Field>
          {form.kind === "family" && (
            <Field label="Who lent it">
              <NativeSelect fullWidth value={form.lender_id} onChange={set("lender_id")}>
                <option value="">Someone not in Chavanni</option>
                {data.people.map((p) => (
                  <option key={p.pan_id} value={p.pan_id}>{p.label}</option>
                ))}
              </NativeSelect>
            </Field>
          )}
          {!lenderHere && (
            <Field label="Lender">
              <Input required maxLength={120} value={form.lender} onChange={set("lender")} />
            </Field>
          )}
          <Field label="Amount borrowed (₹)" optional description="Leave empty if you don't know it yet.">
            <Input inputMode="decimal" value={form.amount} onChange={set("amount")} />
          </Field>
          <Field label="Start date">
            <Input required type="date" max={todayIst()} value={form.start_date} onChange={set("start_date")} />
          </Field>
          <Field label="Interest, % a year" optional description="0 for no interest. Leave empty if you don't know it.">
            <Input inputMode="decimal" value={form.rate} onChange={set("rate")} />
          </Field>
          <Field label="EMI (₹)" optional>
            <Input inputMode="decimal" value={form.emi} onChange={set("emi")} />
          </Field>
          <Field label="Term, months" optional>
            <Input inputMode="numeric" value={form.term_months} onChange={set("term_months")} />
          </Field>
          <Field label="Property" optional>
            <NativeSelect fullWidth value={form.property_id} onChange={set("property_id")}>
              <option value="">None</option>
              {form.property_id && !listed && <option value={form.property_id}>The linked property</option>}
              {data.properties.map((p) => (
                <option key={p.instrument_id} value={p.instrument_id}>{p.name}</option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Closed on" optional>
            <Input type="date" max={todayIst()} value={form.closed_on} onChange={set("closed_on")} />
          </Field>
        </div>
        <ShareFields legend="Who borrowed it, % each" people={data.people} shares={shares} onChange={setShares} />
        <Field label="Note" optional>
          <Textarea maxLength={1000} value={form.note} onChange={set("note")} />
        </Field>
        <FormEnd error={error} busy={busy} onClose={onClose}>
          {loan && (
            <Button className="mr-auto" disabled={busy} onClick={() => setRemoving(true)}>Delete…</Button>
          )}
        </FormEnd>
      </form>
    </Dialog>
  );
};

/** An amount on a day: a loan statement's balance, or what a property is worth. */
export const AmountForm: React.FC<{
  title: string;
  about: string;
  amountLabel: string;
  from?: string;
  url: string;
  body: (day: string, amount: string | null) => object;
  /** Those already saved, which can be removed. */
  saved?: Loan["balances"];
  onClose: () => void;
  onSaved: () => void;
}> = ({ title, about, amountLabel, from, url, body, saved = [], onClose, onSaved }) => {
  const [day, setDay] = useState(todayIst);
  const [amount, setAmount] = useState("");
  const { busy, error, save } = useSaving(onSaved);
  const send = (on: string, value: string | null) => void save(() => postJson(url, body(on, value)));
  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()} title={title} description={about}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          send(day, typedNumber(amount));
        }}
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Date">
            <Input required type="date" min={from} max={todayIst()} value={day} onChange={(e) => setDay(e.target.value)} />
          </Field>
          <Field label={amountLabel}>
            <Input required inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
          </Field>
        </div>
        {saved.length > 0 && (
          <ul aria-label="Saved balances" className="space-y-1 text-sm">
            {saved.map((b) => (
              <li key={b.as_of} className="flex items-center justify-between gap-3 tabular-nums">
                <span>{formatDayMonth(b.as_of)}</span>
                <span className="ml-auto">
                  <Rupees value={b.balance} privacy={false} />
                </span>
                <Button
                  size="sm"
                  variant="link"
                  disabled={busy}
                  aria-label={`Remove the balance of ${formatDayMonth(b.as_of)}`}
                  onClick={() => send(b.as_of, null)}
                >
                  Remove
                </Button>
              </li>
            ))}
          </ul>
        )}
        <FormEnd error={error} busy={busy} onClose={onClose} />
      </form>
    </Dialog>
  );
};
