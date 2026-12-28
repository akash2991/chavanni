import React, { useState } from "react";
import { EmptyState } from "../../components/common/EmptyState";
import { Money } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import { FigureCard } from "../components/FigureCard";
import { LoadError } from "../components/LoadError";
import { LoanCard, type LoanTask } from "../components/loans/LoanCard";
import { AmountForm, LoanForm } from "../components/loans/LoanForm";
import { LoanPayments } from "../components/loans/LoanPayments";
import { OwnersForm, PropertyCard } from "../components/loans/PropertyCard";
import { loanTitle, type Loan, type Loans } from "../components/loans/loanText";
import { useLoaded } from "../hooks/useLoaded";

const Total: React.FC<{ label: string; value: string | null; privacy: boolean }> = ({ label, value, privacy }) => (
  <FigureCard label={label}>
    <div className="text-lg font-semibold tabular-nums sm:text-xl">
      <Money value={value} privacy={privacy} />
    </div>
  </FigureCard>
);

const GRID = "grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3";

/** What the family owes, and net worth after it. Every figure comes from the server. */
export const LoansPage: React.FC<{
  privacy: boolean;
  /** The person chosen in the header, or "" for the family. */
  panId: string;
  /** Something changed that other pages show too. */
  onChanged: () => void;
  onAddProperty: () => void;
}> = ({ privacy, panId, onChanged, onAddProperty }) => {
  const [token, setToken] = useState(0);
  const [open, setOpen] = useState<{ task: LoanTask | "add" | "owners" | "value"; id: number } | null>(null);
  const { data, failed, retry } = useLoaded<Loans>(
    `/api/loans${panId ? `?pan_id=${encodeURIComponent(panId)}` : ""}`,
    token
  );
  const changed = () => {
    setToken((n) => n + 1);
    onChanged();
  };
  const close = () => setOpen(null);
  const saved = () => {
    close();
    changed();
  };
  const loan = data?.loans.find((l) => l.id === open?.id);
  const home = data?.properties.find((p) => p.instrument_id === open?.id);
  const totals = data?.loans_total;
  const closed = data?.loans.filter((l) => l.how === "closed") ?? [];
  const cards = (label: string, loans: Loan[]) => (
    <ul aria-label={label} className={GRID}>
      {loans.map((l) => (
        <li key={l.id} className="min-w-0">
          <LoanCard
            loan={l}
            home={data?.properties.find((p) => p.instrument_id === l.property_id)?.name}
            privacy={privacy}
            onePerson={panId !== ""}
            onTask={(task) => setOpen({ task, id: l.id })}
          />
        </li>
      ))}
    </ul>
  );
  const add = (
    <Button variant="primary" onClick={() => setOpen({ task: "add", id: 0 })}>
      Add a loan
    </Button>
  );
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-semibold tracking-tight">Loans</h1>
        {data && data.loans.length > 0 && add}
      </div>
      {failed && <LoadError title="Loans couldn't be loaded" message={failed} onRetry={retry} />}
      {!data && !failed && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {data && data.loans.length === 0 && (
        <EmptyState
          title="No loans"
          action={
            <>
              {add}
              <Button onClick={onAddProperty}>Add a property</Button>
            </>
          }
        >
          Add what you owe, and net worth is shown after it. For a house, add the property first.
        </EmptyState>
      )}
      {data && totals && (
        <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2 lg:grid-cols-4">
          <Total label="Assets" value={data.total_assets} privacy={privacy} />
          <Total label="Loans" value={totals.owed} privacy={privacy} />
          {Number(totals.lent) > 0 && <Total label="Lent to family" value={totals.lent} privacy={privacy} />}
          <Total label="Net worth" value={data.net_worth} privacy={privacy} />
        </div>
      )}
      {data && data.loans.length > closed.length && cards("Loans", data.loans.filter((l) => l.how !== "closed"))}
      {data && data.properties.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-lg font-semibold tracking-tight">Property</h2>
          <ul aria-label="Property" className={GRID}>
            {data.properties.map((p) => (
              <li key={p.instrument_id} className="min-w-0">
                <PropertyCard home={p} privacy={privacy} onTask={(task) => setOpen({ task, id: p.instrument_id })} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {closed.length > 0 && (
        <details>
          <summary className="cursor-pointer text-lg font-semibold tracking-tight">Closed ({closed.length})</summary>
          <div className="pt-2">{cards("Closed loans", closed)}</div>
        </details>
      )}
      {data && open?.task === "add" && (
        <LoanForm data={data} loan={null} panId={panId} onClose={close} onSaved={saved} />
      )}
      {data && loan && open?.task === "edit" && (
        <LoanForm data={data} loan={loan} panId={panId} onClose={close} onSaved={saved} />
      )}
      {loan && open?.task === "balance" && (
        <AmountForm
          title="Balance on a loan statement"
          about={loanTitle(loan, privacy)}
          amountLabel="Still owed (₹)"
          from={loan.start_date}
          url={`/api/loans/${loan.id}/balances`}
          body={(as_of, balance) => ({ as_of, balance })}
          saved={loan.balances}
          onClose={close}
          onSaved={saved}
        />
      )}
      {loan && open?.task === "payments" && (
        <LoanPayments
          loan={loan}
          title={loanTitle(loan, privacy)}
          privacy={privacy}
          onClose={close}
          onChanged={changed}
        />
      )}
      {home && open?.task === "value" && (
        <AmountForm
          title="What it is worth"
          about={home.name}
          amountLabel="Whole property (₹)"
          url={`/api/loans/properties/${home.instrument_id}/value`}
          body={(as_of, value) => ({ as_of, value })}
          onClose={close}
          onSaved={saved}
        />
      )}
      {data && home && open?.task === "owners" && (
        <OwnersForm home={home} people={data.people} onClose={close} onSaved={saved} />
      )}
    </div>
  );
};
