import React, { useCallback, useState } from "react";
import type { components } from "../../api/schema";
import { InfoTip } from "../../components/common/InfoTip";
import { Money } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import { formatDayMonth } from "../../lib/istDate";
import { useLoaded } from "../hooks/useLoaded";
import { monthLabel } from "./bank/bankShared";
import { count } from "./bank/bankText";
import { DecisionNotice } from "./bank/DecisionNotice";
import { useDecisions, type Decisions } from "./bank/useDecisions";
import { LoadError } from "./LoadError";

type Answer = components["schemas"]["FamilyRentResponse"];
type Year = Answer["years"][number];
type Rule = Answer["rules"][number];

const ABOUT =
  "Family transfers you marked as rent in Bank, or that say rent. They aren't spending or income for the family. " +
  "A payment counts in the financial year it was paid, also when it is for other months, so a month without a " +
  "payment may have been paid in another one. This is a record of payments, not tax advice.";

const months = (list: string[]) => list.map(monthLabel).join(", ");

const PairYear: React.FC<{ row: Year; privacy: boolean }> = ({ row, privacy }) => (
  <li className="space-y-0.5 border-t border-rule px-3 py-2 text-sm">
    <div className="flex flex-wrap items-baseline justify-between gap-x-3">
      <span>
        FY {row.fy}: <strong>{row.payer_label}</strong> paid <strong>{row.receiver_label}</strong>
      </span>
      <Money value={row.amount} privacy={privacy} keepCurrency />
    </div>
    {row.count > 0 && (
      <div className="text-ink-muted">
        {count(row.count, "payment")}: {months(row.paid_months)}
      </div>
    )}
    {row.unpaid_months.length > 0 && <div className="text-warning">No payment in {months(row.unpaid_months)}</div>}
    {row.unknown_months.length > 0 && (
      <div className="text-ink-muted">Not known, as a bank statement is missing: {months(row.unknown_months)}</div>
    )}
  </li>
);

const RuleLine: React.FC<{ rule: Rule; privacy: boolean; decisions: Decisions }> = ({ rule, privacy, decisions }) => (
  <li className="flex flex-wrap items-center justify-between gap-2 text-sm">
    <span>
      {rule.payer_label} to {rule.receiver_label}, from {formatDayMonth(rule.start)}
      {rule.end && ` to ${formatDayMonth(rule.end)}`},{" "}
      {rule.amount === null ? "any amount" : <>only <Money value={rule.amount} privacy={privacy} keepCurrency /></>}
    </span>
    <Button
      size="sm"
      variant="ghost"
      disabled={decisions.busy}
      aria-label={`Remove the rule from ${rule.payer_label} to ${rule.receiver_label}, from ${formatDayMonth(rule.start)}`}
      onClick={() => void decisions.removeRentRule({ payer_id: rule.payer_id, receiver_id: rule.receiver_id, start: rule.start })}
    >
      Remove
    </Button>
  </li>
);

/** Rent one family member pays another, for both people's returns. Nothing when there is none. */
export const FamilyRent: React.FC<{
  /** `pan_id` of one person; "" for the family. */
  owner: string;
  /** One financial year; "" for all. */
  year: string;
  privacy: boolean;
}> = ({ owner, year, privacy }) => {
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState(false);
  const decisions = useDecisions(useCallback(() => setVersion((v) => v + 1), []));
  const url = `/api/bank/family-rent${owner ? `?owner=${encodeURIComponent(owner)}` : ""}`;
  const { data, failed, retry } = useLoaded<Answer>(url, version);
  if (failed) return <LoadError title="Rent within the family couldn't be loaded" message={failed} onRetry={retry} />;
  const years = (data?.years ?? []).filter((y) => !year || y.fy === year);
  const rules = data?.rules ?? [];
  if (years.length === 0 && rules.length === 0 && !decisions.notice) return null;
  const newest = years[0]?.fy;
  const people = (data?.people ?? []).filter((p) => p.fy === newest);
  return (
    <Card as="section" aria-label="Rent within the family">
      <div className="space-y-1 px-3 py-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-1 text-lg font-semibold tracking-tight">
            Rent within the family
            <InfoTip label="How rent within the family is counted" explanation={ABOUT} />
          </h2>
          <Button size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Hide details" : "Show details"}
          </Button>
        </div>
        <DecisionNotice decisions={decisions} />
        {newest ? (
          <ul className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
            {people.map((p) => (
              <li key={p.owner_id}>
                <span className="text-ink-muted">FY {p.fy}</span> · {p.owner_label}{" "}
                {p.paid !== "0.00" && <>paid <strong><Money value={p.paid} privacy={privacy} keepCurrency /></strong></>}
                {p.paid !== "0.00" && p.received !== "0.00" && ", "}
                {p.received !== "0.00" && <>received <strong><Money value={p.received} privacy={privacy} keepCurrency /></strong></>}
                {p.paid === "0.00" && p.received === "0.00" && "no payment"}
              </li>
            ))}
          </ul>
        ) : (
          data && <p className="text-sm text-ink-muted">No payment {year ? `in FY ${year}` : "yet"}.</p>
        )}
      </div>
      {open && (
        <>
          <ul aria-label="Rent by financial year">
            {years.map((row) => (
              <PairYear key={`${row.fy} ${row.payer_id} ${row.receiver_id}`} row={row} privacy={privacy} />
            ))}
          </ul>
          {rules.length > 0 && (
            <div className="space-y-1 border-t border-rule px-3 py-2">
              <h3 className="text-sm font-semibold">Your rules</h3>
              <ul className="space-y-1">
                {rules.map((r) => (
                  <RuleLine key={`${r.payer_id} ${r.receiver_id} ${r.start}`} rule={r} privacy={privacy} decisions={decisions} />
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </Card>
  );
};
