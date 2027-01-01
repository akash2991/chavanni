import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Rupees } from "./bankShared";
import { Badge, Button } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { categoryText, digitsHidden, HIDDEN, payeeText, type BankOverview } from "./bankText";
import { CategoryPicker } from "./CategoryPicker";
import { PaymentNote } from "./PaymentNote";
import { RentForTax } from "./RentForTax";
import { SourceFile } from "./SourceFile";
import { SplitForm, SplitParts } from "./SplitPayment";
import type { Decisions } from "./useDecisions";
import { FilesLink } from "../FilesLink";

export type Explained = components["schemas"]["BankExplainedDto"];

export interface PaymentActions {
  decisions: Decisions;
  onOpenReconcile: () => void;
  onOpenHolding: (instrumentId: number) => void;
}

const Fact: React.FC<{ name: string; children: React.ReactNode }> = ({ name, children }) => (
  <div className="min-w-0">
    <dt className="text-xs text-ink-muted">{name}</dt>
    <dd className="break-words [overflow-wrap:anywhere]">{children}</dd>
  </div>
);

/** The investments a payment, or a group of payments, paid for. */
export const PaidFor: React.FC<{
  payment: Explained;
  privacy: boolean;
  onOpenHolding: (instrumentId: number) => void;
}> = ({ payment, privacy, onOpenHolding }) =>
  payment.paid_for.length > 0 && (
    <ul className="space-y-1.5">
      {payment.paid_for.map((p, i) => (
        <li key={i} className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="break-words">{p.name}</div>
            <div className="text-xs text-ink-muted">
              {formatDayMonth(p.day)}
              {p.units && !privacy && ` · ${p.units} units`}
              {p.usd && ` · ${privacy ? "$••••" : `$${p.usd}`}`}
            </div>
            {p.instrument_id !== null && (
              <Button variant="link" size="sm" onClick={() => onOpenHolding(p.instrument_id!)}>
                Open holding →
              </Button>
            )}
          </div>
          <span className="shrink-0"><Rupees value={p.amount} privacy={privacy} /></span>
        </li>
      ))}
    </ul>
  );

/** Why a payment was made, what it paid for, its category, and the file and row it came from. */
export const PaymentDetail: React.FC<
  {
    payment: Explained;
    data: BankOverview;
    privacy: boolean;
    /** Its investments are already listed once, with the payments it shares them with. */
    listedAbove?: boolean;
  } & PaymentActions
> = ({ payment: r, data, privacy, listedAbove = false, decisions, onOpenReconcile, onOpenHolding }) => {
  const t = r.transaction;
  const category = t && categoryText(data, t);
  const others = t ? t.payee_count - 1 : 0;
  const [splitting, setSplitting] = useState(false);
  const name = payeeText(r.payee, privacy);
  const isSplit = t !== null && t.parts.length > 0;
  return (
    <div className="space-y-3 text-sm">
      <div className="space-y-1.5 border-l-2 border-rule-strong pl-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">{digitsHidden(r.title, privacy)}</span>
          {!r.explained && <Badge tone="warning">Not explained</Badge>}
        </div>
        {/* The server's sentence can name a payee, an account or an amount. */}
        {r.detail && !isSplit && <p className="text-ink-muted">{privacy ? HIDDEN : r.detail}</p>}
        {listedAbove ? <p className="text-ink-muted">They are listed with the group above.</p> : <PaidFor payment={r} privacy={privacy} onOpenHolding={onOpenHolding} />}
        {r.todo
          .filter((x) => x.action !== "category")
          .map((x) => (
            <p key={x.text}>
              {digitsHidden(x.text, privacy)}{" "}
              {x.action === "link" ? (
                <Button variant="link" size="sm" onClick={onOpenReconcile}>
                  Open Reconcile →
                </Button>
              ) : (
                <FilesLink tab="bank" />
              )}
            </p>
          ))}
      </div>
      {t && isSplit && <SplitParts key={`split-${t.id}`} payment={t} name={name} data={data} privacy={privacy} decisions={decisions} />}
      {t && !isSplit && (
        <div className="space-y-1.5">
          <div>
            <span className="text-ink-muted">Category:</span> <strong>{category}</strong>
          </div>
          {splitting ? (
            <SplitForm payment={t} name={name} data={data} privacy={privacy} decisions={decisions} onDone={() => setSplitting(false)} />
          ) : (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <CategoryPicker
            key={t.id}
            data={data}
            txnIds={[t.id]}
            direction={t.direction}
            hasPayee={t.has_payee}
            label={`Change category of ${name}, now ${category}`}
            alwaysNote={others > 0 ? `Also changes ${others} other ${others === 1 ? "payment" : "payments"}` : undefined}
            source={t.source === "user" || t.source === "rule" ? t.source : undefined}
            decisions={decisions}
          />
          {/* The parts need amounts, which privacy mode hides. */}
          {t.can_split && !privacy && (
            <Button size="sm" aria-label={`Split: ${name}`} onClick={() => setSplitting(true)}>Split</Button>
          )}
          </div>
          )}
          {t.family_rent && <RentForTax key={`rent-${t.id}`} payment={t} rent={t.family_rent} privacy={privacy} decisions={decisions} />}
        </div>
      )}
      {t && (
        <PaymentNote
          key={`note-${t.id}`}
          payment={{ txnId: t.id, direction: t.direction, about: t.about }}
          name={name}
          friends={data.friends}
          privacy={privacy}
          decisions={decisions}
        />
      )}
      <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
        {t && <Fact name="Method">{r.method ?? "The bank doesn't say"}</Fact>}
        {t && <Fact name="Reference">{privacy ? HIDDEN : r.reference ?? "None in its own column"}</Fact>}
        {r.narration !== null && <Fact name="Bank's text">{privacy ? HIDDEN : r.narration}</Fact>}
        <Fact name="Where this came from">
          {r.source ? (
            <>
              <SourceFile name={r.source.file_name} fileId={r.source.file_id} row={r.source.row} privacy={privacy} />
              {r.source.period_from && r.source.period_to && (
                <div className="text-xs text-ink-muted">
                  Statement for {formatDayMonth(r.source.period_from)} to {formatDayMonth(r.source.period_to)}
                </div>
              )}
            </>
          ) : (
            "No single file is known"
          )}
        </Fact>
      </dl>
    </div>
  );
};
