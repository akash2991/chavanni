import React, { useCallback, useState } from "react";
import { EmptyState } from "../../components/common/EmptyState";
import { Card, Select } from "../../components/ui";
import { formatDayMonth } from "../../lib/istDate";
import { Fact, Figure, FigureCard } from "../components/FigureCard";
import { FilesLink } from "../components/FilesLink";
import { LoadError } from "../components/LoadError";
import { PanelRange, rangeText } from "../components/PanelRange";
import { Rupees } from "../components/bank/bankShared";
import { count, dayRange, digitsHidden } from "../components/bank/bankText";
import { DecisionNotice } from "../components/bank/DecisionNotice";
import type { PaymentActions } from "../components/bank/PaymentDetail";
import { BankPayment, PaymentList, PaymentRow } from "../components/bank/PaymentRows";
import { useDecisions } from "../components/bank/useDecisions";
import { type Card as CreditCard, cardKey, cardName, type Cards, cardUnknown } from "../components/cards/cardText";
import { CardMonths } from "../components/cards/CardMonths";
import { useRangedReport } from "../hooks/useRangedReport";

const Total: React.FC<{ data: Cards; privacy: boolean }> = ({ data, privacy }) => (
  <FigureCard
    strong
    className="h-full"
    label="Card bills paid"
    figure={
      <div className="space-y-2 py-2">
        <div className="font-serif-display text-3xl font-semibold leading-none tracking-tight 2xl:text-4xl">
          <Rupees value={data.total} privacy={privacy} whole />
        </div>
        <p className="text-sm">
          {data.total === null ? "No bank statement covers these dates." : `${count(data.payments.length, "payment")}, ${count(new Set(data.payments.map((p) => p.card_id)).size, "card")}`}
        </p>
      </div>
    }
  >
    <p className="text-sm text-ink-muted">{rangeText(data.range)}</p>
    <p className="text-sm">
      What was bought, what is still owed, the limit and the due date aren&apos;t known until card statements are added.
    </p>
    {data.gaps.length > 0 && (
      <p className="text-sm text-warning">
        No statement, so a bill may be missing:{" "}
        {data.gaps.map((g) => `${g.owner_label}, ${digitsHidden(g.account, privacy)} (${dayRange(g.start, g.end)})`).join("; ")}.
      </p>
    )}
  </FigureCard>
);

const OneCard: React.FC<{ card: CreditCard; paidKnown: boolean; privacy: boolean }> = ({ card, paidKnown, privacy }) => {
  const name = cardName(card, privacy);
  const payers = card.payers.map((p) => p.owner_label).join(" and ");
  const unknown = cardUnknown(card);
  return (
    <FigureCard
      label={`${name}, ${payers}`}
      title={<span className="text-ink">{name}</span>}
      className="h-full"
      figure={<Figure><Rupees value={paidKnown ? card.paid : null} privacy={privacy} whole /></Figure>}
    >
      <p className="text-sm text-ink-muted">
        Paid by {payers} · last <Rupees value={card.last_amount} privacy={privacy} whole /> on {formatDayMonth(card.last_paid)}
      </p>
      {unknown && <p className="text-sm text-ink-muted">{unknown}</p>}
      <dl className="grid grid-cols-3 gap-2 border-t border-rule pt-2 text-sm">
        <Fact name="Owed now">—</Fact>
        <Fact name="Limit">—</Fact>
        <Fact name="Due date">—</Fact>
      </dl>
    </FigureCard>
  );
};

const Payments: React.FC<{ data: Cards; token: unknown; privacy: boolean } & PaymentActions> = ({ data, token, privacy, ...actions }) => {
  const [chosen, setChosen] = useState("all");
  const paid = data.cards.filter((c) => c.count > 0);
  // The card chosen can have nothing in other dates.
  const card = paid.some((c) => String(c.id) === chosen) ? chosen : "all";
  const rows = data.payments.filter((p) => card === "all" || String(p.card_id) === card);
  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold tracking-tight">Payments</h2>
        {paid.length > 1 && (
          <Select
            label="Payments for"
            size="sm"
            className="w-56"
            value={card}
            onValueChange={setChosen}
            options={[
              { value: "all", label: "All cards" },
              ...paid.map((c) => ({ value: String(c.id), label: cardKey(c, paid, privacy) })),
            ]}
          />
        )}
      </div>
      {rows.length === 0 ? (
        <p className="text-sm text-ink-muted">No card bill found in these dates.</p>
      ) : (
        <PaymentList
          key={card}
          rows={rows}
          row={(p) => (
            <PaymentRow
              key={p.txn_id}
              line={
                <>
                  <span className="min-w-0 flex-1">
                    <span className="block break-words font-semibold">{cardName(data.cards[p.card_id], privacy)}</span>
                    <span className="block text-sm text-ink-muted">
                      {formatDayMonth(p.day)} · from {p.owner_label}, {digitsHidden(p.account, privacy)}
                    </span>
                  </span>
                  <span className="shrink-0 text-right font-semibold tabular-nums"><Rupees value={p.amount} privacy={privacy} /></span>
                </>
              }
            >
              <BankPayment txnId={p.txn_id} token={token} privacy={privacy} {...actions} />
            </PaymentRow>
          )}
        />
      )}
    </section>
  );
};

/** Card bills, as the bank statements show them. Figures and which card is which come from the server. */
export const CardsPage: React.FC<{
  privacy: boolean;
  themeKey: string;
  /** The person or HUF chosen in the header, or "" for the family. */
  owner: string;
  onOpenReconcile: () => void;
  onOpenHolding: (instrumentId: number) => void;
}> = ({ privacy, themeKey, owner, onOpenReconcile, onOpenHolding }) => {
  const [token, setToken] = useState(0);
  const changed = useCallback(() => setToken((n) => n + 1), []);
  const decisions = useDecisions(changed);
  const report = useRangedReport<Cards>("cards", `/api/bank/cards${owner ? `?${new URLSearchParams({ owner })}` : ""}`, token);
  const { data, failed, retry } = report;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-semibold tracking-tight">Credit cards</h1>
        {data && data.cards.length > 0 && <PanelRange of="Credit cards" range={report} />}
      </div>
      {failed && <LoadError title="Credit cards couldn't be loaded" message={failed} onRetry={retry} />}
      {!data && !failed && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {data && data.cards.length === 0 && (
        <EmptyState
          title={data.has_statements ? "No card bill found" : "No bank statements yet"}
          action={!data.has_statements && <FilesLink tab="bank" />}
        >
          {data.has_statements
            ? "A bill paid from a bank account shows here. If one has another category, change it to Card payment in Bank."
            : "Card bills are found in bank statements."}
        </EmptyState>
      )}
      {data && data.cards.length > 0 && (
        <>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
            <Total data={data} privacy={privacy} />
            <CardMonths data={data} themeKey={themeKey} privacy={privacy} />
          </div>
          <section className="space-y-2">
            <h2 className="text-lg font-semibold tracking-tight">Cards</h2>
            <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {data.cards.map((c) => (
                <li key={c.id} className="min-w-0"><OneCard card={c} paidKnown={data.total !== null} privacy={privacy} /></li>
              ))}
            </ul>
          </section>
          <Payments
            data={data} token={token} privacy={privacy} decisions={decisions}
            onOpenReconcile={onOpenReconcile} onOpenHolding={onOpenHolding}
          />
        </>
      )}
      <DecisionNotice decisions={decisions} />
    </div>
  );
};
