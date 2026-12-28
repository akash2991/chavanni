import React, { useState } from "react";
import { InfoTip } from "../../../components/common/InfoTip";
import { Money } from "../../../components/money/Money";
import { Button, Dialog } from "../../../components/ui";
import { apiJson } from "../../../lib/api";
import { formatDayMonth } from "../../../lib/istDate";
import { Fact, FigureCard } from "../FigureCard";
import { Rupees } from "../bank/bankShared";
import { HIDDEN, payeeText } from "../bank/bankText";
import type { LoanProperty, Loans } from "./loanText";
import { FormEnd, givenShares, ShareFields, sharesOf, useSaving } from "./saving";

type Details = NonNullable<LoanProperty["details"]>;
type Paid = Details["parts"][number];

const payer = (p: Paid, privacy: boolean) =>
  p.paid_by === null ? "Payer not given" : payeeText(p.paid_by, privacy && !p.in_family);

const Lines: React.FC<{ title: string; total: string; privacy: boolean; lines: { text: string; about: string; amount: string }[] }> = ({
  title, total, privacy, lines,
}) => (
  <div className="pt-2">
    <h3 className="flex justify-between gap-3 font-semibold">
      <span>{title}</span>
      <Rupees value={total} privacy={privacy} whole />
    </h3>
    <ul>
      {lines.map((line, n) => (
        <li key={n} className="flex justify-between gap-3 py-0.5">
          <span className="min-w-0 break-words">
            {line.text}
            {line.about && <span className="text-ink-muted"> · {line.about}</span>}
          </span>
          <Rupees value={line.amount} privacy={privacy} whole />
        </li>
      ))}
    </ul>
  </div>
);

/** A property, what is owed on it, and folded away who paid for it and what buying it cost. */
export const PropertyCard: React.FC<{
  home: LoanProperty;
  /** The names of the loans that paid for it. */
  loans: string[];
  privacy: boolean;
  onTask: (task: "owners" | "value") => void;
}> = ({ home, loans, privacy, onTask }) => {
  const { details } = home;
  const button = (task: "owners" | "value", text: string) => (
    <Button
      size="sm"
      variant="link"
      aria-label={`${text}: ${home.name}`}
      disabled={privacy}
      title={privacy ? HIDDEN : undefined}
      onClick={() => onTask(task)}
    >
      {text}
    </Button>
  );
  return (
    <FigureCard
      label={home.name}
      className="h-full"
      figure={
        <div className="text-2xl font-semibold tabular-nums">
          <Money value={home.value} privacy={privacy} />
        </div>
      }
      footer={
        <div className="flex flex-wrap justify-center gap-x-5">
          {button("value", "Value")}
          {details && button("owners", "Owners")}
        </div>
      }
    >
      <div className="space-y-2 text-sm">
        <p className="flex flex-wrap items-center gap-x-2 text-ink-muted">
          {home.at_purchase_price ? "Price paid" : "Value entered"}
          {home.value_date && ` · ${formatDayMonth(home.value_date)}`}
          {home.at_purchase_price && (
            <InfoTip
              label="Not valued yet"
              ariaLabel={`${home.name}: not valued yet`}
              explanation="Gain, XIRR and TWR leave it out until you enter what it is worth."
            >
              <span className="font-label text-2xs font-semibold label-case tracking-wider text-highlight underline decoration-highlight decoration-dotted underline-offset-2">
                Not valued yet
              </span>
            </InfoTip>
          )}
        </p>
        {home.owed !== null && (
          <dl className="grid grid-cols-2 gap-x-4">
            <Fact name="Loans on it">
              <Money value={home.owed} privacy={privacy} />
            </Fact>
            <Fact name="Home equity">
              <span className="font-semibold">
                <Money value={home.equity} privacy={privacy} />
              </span>
            </Fact>
          </dl>
        )}
        {loans.length > 0 && (
          <p className="text-ink-muted">
            Paid for with <a href="#loans" className="underline underline-offset-2">{loans.join("; ")}</a>
          </p>
        )}
        {details && (
          <>
            <p className="text-ink-muted">{details.owners.map((o) => `${o.label} ${o.share}%`).join(", ")}</p>
            <details className="border-t border-rule pt-2">
              <summary className="cursor-pointer font-semibold">Who paid, and costs</summary>
              <Lines
                title="Price"
                total={details.paid}
                privacy={privacy}
                lines={details.parts.map((p) => ({
                  text: payer(p, privacy), about: p.day ? formatDayMonth(p.day) : "", amount: p.amount,
                }))}
              />
              {Number(details.paid) < Number(details.price) && (
                <p className="text-ink-muted">
                  Of <Rupees value={details.price} privacy={privacy} whole /> in all
                </p>
              )}
              {details.costs.length > 0 && (
                <Lines
                  title="Buying costs"
                  total={details.costs_total}
                  privacy={privacy}
                  lines={details.costs.map((c) => ({
                    text: c.kind, about: c.paid_by === null ? "" : payer(c, privacy), amount: c.amount,
                  }))}
                />
              )}
            </details>
          </>
        )}
      </div>
    </FigureCard>
  );
};

export const OwnersForm: React.FC<{
  home: LoanProperty;
  people: Loans["people"];
  onClose: () => void;
  onSaved: () => void;
}> = ({ home, people, onClose, onSaved }) => {
  const [shares, setShares] = useState(() => sharesOf(home.details?.owners ?? []));
  const { busy, error, save } = useSaving(onSaved);
  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()} title="Owners" description={home.name}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          void save(() =>
            apiJson(`/api/loans/properties/${home.instrument_id}/owners`, {
              method: "PUT",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ owners: givenShares(shares) }),
            })
          );
        }}
      >
        <ShareFields legend="Who owns it, % each" people={people} shares={shares} onChange={setShares} />
        <p className="text-sm text-ink-muted">Counts from the first purchase. Loans keep their own shares.</p>
        <FormEnd error={error} busy={busy} onClose={onClose} />
      </form>
    </Dialog>
  );
};
