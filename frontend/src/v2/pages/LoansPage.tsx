import React from "react";
import { EmptyState } from "../../components/common/EmptyState";
import { Money } from "../../components/money/Money";
import { Card } from "../../components/ui";
import { FigureCard } from "../components/FigureCard";
import { LoadError } from "../components/LoadError";
import { LoanCard } from "../components/loans/LoanCard";
import type { Loans } from "../components/loans/loanText";
import { useLoaded } from "../hooks/useLoaded";

const Total: React.FC<{ label: string; value: string | null; privacy: boolean }> = ({ label, value, privacy }) => (
  <FigureCard label={label}>
    <div className="text-lg font-semibold tabular-nums sm:text-xl">
      <Money value={value} privacy={privacy} />
    </div>
  </FigureCard>
);

/** What the family owes, and net worth after it. Every figure comes from the server. */
export const LoansPage: React.FC<{
  privacy: boolean;
  /** The person chosen in the header, or "" for the family. */
  panId: string;
}> = ({ privacy, panId }) => {
  const { data, failed, retry } = useLoaded<Loans>(
    `/api/loans${panId ? `?pan_id=${encodeURIComponent(panId)}` : ""}`,
    0
  );
  const totals = data?.loans_total;
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold tracking-tight">Loans</h1>
      {failed && <LoadError title="Loans couldn't be loaded" message={failed} onRetry={retry} />}
      {!data && !failed && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {data && data.loans.length === 0 && (
        <EmptyState title="No loans">
          Add loans from a file with <code className="font-mono text-sm">chavanni loans load</code>. Net worth is
          then shown after them. For a house, add the property first.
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
      {data && data.loans.length > 0 && (
        <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data.loans.map((loan) => (
            <li key={loan.id} className="min-w-0">
              <LoanCard
                loan={loan}
                home={data.properties.find((p) => p.instrument_id === loan.property_id)}
                privacy={privacy}
                onePerson={panId !== ""}
              />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};
