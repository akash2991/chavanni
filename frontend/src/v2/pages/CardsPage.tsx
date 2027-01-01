import React, { useCallback, useState } from "react";
import { EmptyState } from "../../components/common/EmptyState";
import { Card, Select } from "../../components/ui";
import { formatDayMonth } from "../../lib/istDate";
import { Figure, FigureCard } from "../components/FigureCard";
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
import { PlanBlock } from "../components/planning/PlanBlock";
import { useRangedReport } from "../hooks/useRangedReport";
import { SectionStrip } from "../components/SectionStrip";
import { useSection } from "../lib/section";

const PARTS = ["cards", "payments"] as const;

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
      <details className="text-sm">
        <summary className="cursor-pointer text-warning">
          A bill may be missing: {count(new Set(data.gaps.map((g) => g.account)).size, "account")} without some statements
        </summary>
        <ul className="pt-1 text-ink-muted">
          {data.gaps.map((g) => (
            <li key={`${g.account} ${g.start}`}>
              {g.owner_label}, {digitsHidden(g.account, privacy)}: {dayRange(g.start, g.end)}
            </li>
          ))}
        </ul>
      </details>
    )}
  </FigureCard>
);

const payersOf = (card: CreditCard) => card.payers.map((p) => p.owner_label).join(" and ");

const LastPaid: React.FC<{ card: CreditCard; privacy: boolean }> = ({ card, privacy }) => (
  <>
    Paid by {payersOf(card)} · last <Rupees value={card.last_amount} privacy={privacy} whole /> on {formatDayMonth(card.last_paid)}
  </>
);

const OneCard: React.FC<{ card: CreditCard; privacy: boolean }> = ({ card, privacy }) => {
  const name = cardName(card, privacy);
  const unknown = cardUnknown(card);
  return (
    <FigureCard
      label={`${name}, ${payersOf(card)}`}
      title={<span className="text-ink">{name}</span>}
      className="h-full"
      figure={<Figure><Rupees value={card.paid} privacy={privacy} whole /></Figure>}
    >
      <p className="text-sm text-ink-muted"><LastPaid card={card} privacy={privacy} /></p>
      {unknown && <p className="text-sm text-ink-muted">{unknown}</p>}
    </FigureCard>
  );
};

/** A card for each one paid in the chosen days; the others wait in one closed line. */
const CardList: React.FC<{ data: Cards; privacy: boolean }> = ({ data, privacy }) => {
  const paid = data.cards.filter((c) => c.count > 0);
  const others = data.cards.filter((c) => c.count === 0);
  return (
    <section className="space-y-2">
      <h2 className="sr-only">Cards</h2>
      {paid.length > 0 && (
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {paid.map((c) => (
            <li key={c.id} className="min-w-0"><OneCard card={c} privacy={privacy} /></li>
          ))}
        </ul>
      )}
      {others.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-ink-muted">
            {data.total === null ? "Paid at other times" : "Not paid in this period"} ({others.length})
          </summary>
          <ul className="space-y-1 pt-2">
            {others.map((c) => (
              <li key={c.id}>
                <span className="font-semibold">{cardName(c, privacy)}</span>{" "}
                <span className="text-ink-muted"><LastPaid card={c} privacy={privacy} /></span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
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
      <div className="flex flex-wrap items-center justify-end gap-2">
        <h2 className="sr-only">Payments</h2>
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
  const [part, setPart] = useSection("cards", PARTS);
  return (
    <div className="space-y-6">
      {/* The tab above names the page, so its title is for screen readers only. */}
      <div className="flex flex-wrap items-center justify-end gap-2">
        <h1 className="sr-only">Credit cards</h1>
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
          <SectionStrip
            level="inner"
            label="Parts of Credit cards"
            current={part}
            onChoose={setPart}
            items={[
              { value: "cards", label: "Cards", count: data.cards.length },
              { value: "payments", label: "Payments", count: data.payments.length },
            ]}
          />
          {part === "cards" ? (
            <>
              <PlanBlock place="cards" privacy={privacy} />
              <CardList data={data} privacy={privacy} />
            </>
          ) : (
            <Payments
              data={data} token={token} privacy={privacy} decisions={decisions}
              onOpenReconcile={onOpenReconcile} onOpenHolding={onOpenHolding}
            />
          )}
        </>
      )}
      <DecisionNotice decisions={decisions} />
    </div>
  );
};
