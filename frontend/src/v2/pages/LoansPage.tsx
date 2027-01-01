import React, { useState } from "react";
import { EmptyState } from "../../components/common/EmptyState";
import { Money } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import { FigureCard } from "../components/FigureCard";
import { LoadError } from "../components/LoadError";
import { DecisionNotice } from "../components/bank/DecisionNotice";
import { Friends } from "../components/bank/People";
import { useDecisions } from "../components/bank/useDecisions";
import { BankLoanCard } from "../components/loans/BankLoanCard";
import { ClosedLoans } from "../components/loans/ClosedLoans";
import { LoanCard, type LoanTask } from "../components/loans/LoanCard";
import { AmountForm, LoanForm } from "../components/loans/LoanForm";
import { LoanPayments } from "../components/loans/LoanPayments";
import { loanTitle, type Loan, type Loans } from "../components/loans/loanText";
import { useLoaded } from "../hooks/useLoaded";
import { PlanBlock } from "../components/planning/PlanBlock";
import { SectionStrip } from "../components/SectionStrip";
import { useSection } from "../lib/section";

const PARTS = ["loans", "bank", "friends"] as const;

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
}> = ({ privacy, panId, onChanged }) => {
  const [token, setToken] = useState(0);
  const [open, setOpen] = useState<{ task: LoanTask | "add"; id: number } | null>(null);
  const { data, failed, retry } = useLoaded<Loans>(
    `/api/loans${panId ? `?pan_id=${encodeURIComponent(panId)}` : ""}`,
    token
  );
  const changed = () => {
    setToken((n) => n + 1);
    onChanged();
  };
  const decisions = useDecisions(changed);
  const close = () => setOpen(null);
  const saved = () => {
    close();
    changed();
  };
  const loan = data?.loans.find((l) => l.id === open?.id);
  const totals = data?.loans_total;
  const empty = data && ![data.loans, data.from_bank, data.friends, data.unnamed].some((list) => list.length > 0);
  const closed = data?.loans.filter((l) => l.how === "closed") ?? [];
  const [chosen, setPart] = useSection("loans", PARTS);
  const friendCount = (data?.friends.length ?? 0) + (data?.unnamed.length ?? 0);
  const parts = [
    { value: "loans" as const, label: "Loans", count: data?.loans.length ?? 0 },
    { value: "bank" as const, label: "Seen in the bank", count: data?.from_bank.length ?? 0 },
    { value: "friends" as const, label: "Lent to friends", count: friendCount },
  ].filter((p) => p.count > 0);
  // The one the address names stays until the answer is here, so a reload doesn't jump.
  const part = !data || parts.some((p) => p.value === chosen) ? chosen : (parts[0]?.value ?? "loans");
  const cards = (loans: Loan[]) => (
    <ul aria-label="Loans" className={GRID}>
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
        {data && !empty && add}
      </div>
      {failed && <LoadError title="Loans couldn't be loaded" message={failed} onRetry={retry} />}
      {!data && !failed && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {empty && (
        <EmptyState
          title="No loans"
          action={add}
        >
          Add what you owe, and net worth is shown after it.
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
      <SectionStrip level="inner" label="Parts of Loans" current={part} onChoose={setPart} items={parts} />
      {part === "loans" && <PlanBlock place="loans" privacy={privacy} />}
      {part === "loans" && data && data.loans.length > closed.length && cards(data.loans.filter((l) => l.how !== "closed"))}
      {part === "bank" && data && data.from_bank.length > 0 && (
        <section className="space-y-2">
          <h2 className="sr-only">Seen in the bank</h2>
          <ul aria-label="Seen in the bank" className={GRID}>
            {data.from_bank.map((l) => (
              <li key={`${l.owner_label}-${l.name}-${l.first_day}`} className="min-w-0">
                <BankLoanCard loan={l} privacy={privacy} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {part === "loans" && closed.length > 0 && (
        <details>
          <summary className="cursor-pointer text-lg font-semibold tracking-tight">Closed ({closed.length})</summary>
          <div className="pt-2">
            <ClosedLoans loans={closed} privacy={privacy} onTask={(task, id) => setOpen({ task, id })} />
          </div>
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
          from={loan.start_date ?? undefined}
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
      {part === "friends" && data && friendCount > 0 && <Friends friends={data.friends} unnamed={data.unnamed} privacy={privacy} decisions={decisions} />}
      <DecisionNotice decisions={decisions} />
    </div>
  );
};
