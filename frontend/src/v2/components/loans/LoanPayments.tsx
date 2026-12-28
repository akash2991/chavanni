import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Button, Callout, Dialog, Field, Input } from "../../../components/ui";
import { useLoaded } from "../../hooks/useLoaded";
import { LoadError } from "../LoadError";
import { errorText, postJson, RecordLine } from "../bank/bankShared";
import { count, digitsHidden, payeeText } from "../bank/bankText";
import type { Loan } from "./loanText";

type Payments = components["schemas"]["LoanPaymentsResponse"];
type Payment = Payments["linked"][number];

/** The bank payments that repaid a loan, and others that may have. */
export const LoanPayments: React.FC<{
  loan: Loan;
  title: string;
  privacy: boolean;
  onClose: () => void;
  onChanged: () => void;
}> = ({ loan, title, privacy, onClose, onChanged }) => {
  const [typed, setTyped] = useState("");
  const [find, setFind] = useState("");
  const [token, setToken] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const url = `/api/loans/${loan.id}/payments`;
  const { data, failed, retry } = useLoaded<Payments>(`${url}?${new URLSearchParams({ find })}`, token);

  const link = async (p: Payment, linked: boolean, always = false) => {
    setBusy(true);
    setError("");
    try {
      await postJson(url, { txn_ids: [p.txn_id], linked, always });
      setToken((n) => n + 1);
      onChanged();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  const line = (p: Payment, actions: React.ReactNode) => (
    <li key={p.txn_id} className="space-y-1 border-t border-rule py-2 text-sm first:border-t-0">
      <RecordLine
        day={p.day}
        text={payeeText(p.payee, privacy)}
        detail={`${p.owner_label}, ${digitsHidden(p.account, privacy)}`}
        amount={p.amount}
        privacy={privacy}
      />
      <div className="flex flex-wrap gap-x-4">{actions}</div>
    </li>
  );
  // Only the newest payment to a payee offers all of them, so the choice isn't on every line.
  const offered = new Set<string>();
  const offerAll = (p: Payment) => {
    if (!p.can_always || offered.has(p.payee)) return false;
    offered.add(p.payee);
    return true;
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()} title="Payments" description={title}>
      <div className="space-y-4">
        {failed && <LoadError title="Payments couldn't be loaded" message={failed} onRetry={retry} />}
        {error && <Callout tone="error">{error}</Callout>}
        {data && !data.has_bank && (
          <p className="text-sm text-ink-muted">Import your bank statements first, then link the payments here.</p>
        )}
        {data?.has_bank && (
          <>
            <section aria-label="Linked payments">
              <h3 className="text-base font-semibold">Linked ({data.linked.length})</h3>
              {data.linked.length === 0 && <p className="text-sm text-ink-muted">None yet.</p>}
              <ul>
                {data.linked.map((p) =>
                  line(
                    p,
                    <>
                      <Button size="sm" variant="link" disabled={busy} onClick={() => void link(p, false)}>
                        Not this loan
                      </Button>
                      {p.by_payee && offerAll(p) && (
                        <Button size="sm" variant="link" disabled={busy} onClick={() => void link(p, false, true)}>
                          Stop linking this payee
                        </Button>
                      )}
                    </>
                  )
                )}
              </ul>
            </section>
            <section aria-label="Find payments" className="space-y-2">
              <h3 className="text-base font-semibold">{find ? "Found" : "May be for this loan"}</h3>
              <form
                className="flex items-end gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  setFind(typed.trim());
                }}
              >
                <Field label="Payee or amount" className="flex-1">
                  <Input value={typed} maxLength={100} onChange={(e) => setTyped(e.target.value)} />
                </Field>
                <Button type="submit">Find</Button>
              </form>
              {data.found.length === 0 && <p className="text-sm text-ink-muted">No payments found.</p>}
              <ul>
                {data.found.map((p) =>
                  line(
                    p,
                    <>
                      <Button size="sm" variant="link" disabled={busy} onClick={() => void link(p, true)}>
                        Link
                      </Button>
                      {offerAll(p) && (
                        <Button size="sm" variant="link" disabled={busy} onClick={() => void link(p, true, true)}>
                          Always link this payee{p.payee_count > 1 && ` (${count(p.payee_count, "payment")})`}
                        </Button>
                      )}
                    </>
                  )
                )}
              </ul>
              {data.found_count > data.found.length && (
                <p className="text-sm text-ink-muted">
                  The newest {data.found.length} of {data.found_count}. Search to see others.
                </p>
              )}
            </section>
          </>
        )}
        {!data && !failed && <p role="status" className="text-sm text-ink-muted">Loading…</p>}
      </div>
    </Dialog>
  );
};
