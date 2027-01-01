import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Button, Callout, Dialog } from "../../../components/ui";
import { useLoaded } from "../../hooks/useLoaded";
import { LoadError } from "../LoadError";
import { errorText, postJson } from "../bank/bankShared";
import { count } from "../bank/bankText";
import { FindPayments, MoreFound, PaymentLine } from "./paymentList";
import type { Loan } from "./loanText";
import { SaidPayments } from "./SaidPayments";

type Payments = components["schemas"]["LoanPaymentsResponse"];
type Payment = Payments["linked"][number];

/** The bank payments a loan came in by and was repaid with, and others that may be part of it. */
export const LoanPayments: React.FC<{
  loan: Loan;
  title: string;
  privacy: boolean;
  onClose: () => void;
  onChanged: () => void;
}> = ({ loan, title, privacy, onClose, onChanged }) => {
  const [find, setFind] = useState("");
  const [token, setToken] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const url = `/api/loans/${loan.id}/payments`;
  const { data, failed, retry } = useLoaded<Payments>(`${url}?${new URLSearchParams({ find })}`, token);

  const send = async (to: string, body: unknown): Promise<boolean> => {
    setBusy(true);
    setError("");
    try {
      await postJson(to, body);
      setToken((n) => n + 1);
      onChanged();
      return true;
    } catch (err) {
      setError(errorText(err));
      return false;
    } finally {
      setBusy(false);
    }
  };
  const link = (p: Payment, linked: boolean, always = false) => send(url, { txn_ids: [p.txn_id], linked, always });
  const line = (p: Payment, actions: React.ReactNode) => (
    <PaymentLine key={p.txn_id} payment={p} kind={p.direction === "in" ? "Borrowed" : "Paid back"} privacy={privacy}>{actions}</PaymentLine>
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
        {data && (
          <SaidPayments
            payments={data.said}
            privacy={privacy}
            busy={busy}
            onAdd={(payment) => send(`/api/loans/${loan.id}/said-payments`, payment)}
            onRemove={(id) => void send(`/api/loans/${loan.id}/said-payments/${id}/remove`, {})}
          />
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
              <FindPayments onFind={setFind} />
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
              <MoreFound shown={data.found.length} count={data.found_count} />
            </section>
          </>
        )}
        {!data && !failed && <p role="status" className="text-sm text-ink-muted">Loading…</p>}
      </div>
    </Dialog>
  );
};
