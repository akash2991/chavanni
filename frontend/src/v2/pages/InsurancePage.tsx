import React, { useCallback, useState } from "react";
import { Card, SegmentedControl } from "../../components/ui";
import { FigureCard } from "../components/FigureCard";
import { FilesLink } from "../components/FilesLink";
import { LoadError } from "../components/LoadError";
import { Rupees } from "../components/bank/bankShared";
import { DecisionNotice } from "../components/bank/DecisionNotice";
import { useDecisions } from "../components/bank/useDecisions";
import { ByHand } from "../components/insurance/ByHand";
import {
  fitsWhat, type Insurance, type InsuranceType, typeLabel, TYPES, type What, WHATS,
} from "../components/insurance/insuranceText";
import { Claims } from "../components/insurance/Claims";
import { NeedsType } from "../components/insurance/NeedsType";
import { Payments } from "../components/insurance/Payments";
import { Policies } from "../components/insurance/Policies";
import { useRangedReport } from "../hooks/useRangedReport";

const Costs: React.FC<{ title: string; costs: [string, string][]; privacy: boolean }> = ({ title, costs, privacy }) => (
  <FigureCard label={title} className="h-full">
    <dl className="space-y-1">
      {costs.map(([name, yearly]) => (
        <div key={name} className="flex flex-wrap items-baseline justify-between gap-x-3">
          <dt>{name}</dt>
          <dd className="font-semibold tabular-nums"><Rupees value={yearly} privacy={privacy} whole /></dd>
        </div>
      ))}
    </dl>
  </FigureCard>
);

/** What current policies cost a year: the same figure as Insurance on the Recurring page. */
const Totals: React.FC<{ data: Insurance; owner: string; privacy: boolean }> = ({ data, owner, privacy }) => (
  <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
    <FigureCard
      strong
      className="h-full"
      label="Premiums a year"
      figure={
        <div className="py-2 font-serif-display text-3xl font-semibold leading-none tracking-tight 2xl:text-4xl">
          <Rupees value={data.total && data.total.yearly} privacy={privacy} whole />
        </div>
      }
    >
      <p className="text-sm text-ink-muted">
        {data.total === null ? "No policy with a known premium yet." : `${data.total.count} ${data.total.count === 1 ? "policy" : "policies"}, as counted in Recurring.`}
      </p>
    </FigureCard>
    {data.types.length > 0 && <Costs title="By type" costs={data.types.map((t) => [typeLabel(t.type), t.yearly])} privacy={privacy} />}
    {!owner && data.owners.length > 0 && <Costs title="By person" costs={data.owners.map((o) => [o.owner_label, o.yearly])} privacy={privacy} />}
  </div>
);

/** Every premium, claim and maturity payment in one place. Figures come from the server. */
export const InsurancePage: React.FC<{
  privacy: boolean;
  /** The person or HUF chosen in the header, or "" for the family. */
  owner: string;
  onOpenReconcile: () => void;
  onOpenHolding: (instrumentId: number) => void;
}> = ({ privacy, owner, onOpenReconcile, onOpenHolding }) => {
  const [type, setType] = useState<InsuranceType | "all">("all");
  const [what, setWhat] = useState<What>("all");
  const [token, setToken] = useState(0);
  const changed = useCallback(() => setToken((n) => n + 1), []);
  const decisions = useDecisions(changed);
  const report = useRangedReport<Insurance>(
    "insurance", `/api/bank/insurance${owner ? `?${new URLSearchParams({ owner })}` : ""}`, token
  );
  const { data, failed, retry } = report;
  const other = data !== null && (data.policies.some((p) => p.type === "other") || data.rows.some((r) => r.type === "other"));
  const types = TYPES.filter((t) => t.value !== "other" || other);
  const unknown = data?.policies.filter((p) => p.type === null) ?? [];
  // "Other" can go while it is chosen, when its last payment gets a type.
  const chosen = types.some((t) => t.value === type) ? type : "all";
  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold tracking-tight">Insurance</h1>
      {failed && <LoadError title="Insurance couldn't be loaded" message={failed} onRetry={retry} />}
      {!data && !failed && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {data && (
        <>
          <Totals data={data} owner={owner} privacy={privacy} />
          <NeedsType rows={data.needs_type} privacy={privacy} decisions={decisions} />
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <SegmentedControl<InsuranceType | "all">
              label="Type of insurance"
              size="sm"
              value={chosen}
              onValueChange={setType}
              items={[{ value: "all", label: "All" }, ...types]}
            />
            <SegmentedControl<What> label="What to show" size="sm" value={what} onValueChange={setWhat} items={WHATS} />
          </div>
          {(what === "all" || what === "premium") &&
            types.filter((t) => chosen === "all" || t.value === chosen).map((t) => {
              const own = data.policies.filter((p) => p.type === t.value);
              return (
                <section key={t.value} aria-label={t.label} className="space-y-2">
                  <h2 className="text-lg font-semibold tracking-tight">{t.label}</h2>
                  {own.length > 0 ? (
                    <Policies name={t.label} policies={own} privacy={privacy} decisions={decisions} />
                  ) : (
                    <p className="text-sm text-ink-muted">
                      No {t.value === "lic" ? "LIC" : t.label.toLowerCase()} premium found in the bank statements here. If it is paid by card, add it below.{" "}
                      {!data.has_statements && <FilesLink tab="bank" />}
                    </p>
                  )}
                </section>
              );
            })}
          {(what === "all" || what === "premium") && chosen === "all" && unknown.length > 0 && (
            <section aria-label="Type not known" className="space-y-2">
              <h2 className="text-lg font-semibold tracking-tight">Type not known</h2>
              <Policies name="Type not known" policies={unknown} privacy={privacy} decisions={decisions} />
            </section>
          )}
          {(what === "all" || what === "claim") && (
            <Claims
              claims={data.claims.filter((c) => chosen === "all" || c.type === chosen)}
              people={data.people} owner={owner} privacy={privacy} decisions={decisions}
            />
          )}
          <Payments
            claims={data.claims}
            people={data.people}
            rows={data.rows.filter((r) => (chosen === "all" || r.type === chosen) && fitsWhat(r, what))}
            sums={data.sums.find((s) => s.type === chosen)}
            days={data.range}
            range={report}
            filtered={chosen !== "all" || what !== "all"}
            privacy={privacy}
            token={token}
            decisions={decisions}
            onOpenReconcile={onOpenReconcile}
            onOpenHolding={onOpenHolding}
          />
          <ByHand data={data} owner={owner} privacy={privacy} decisions={decisions} />
        </>
      )}
      <DecisionNotice decisions={decisions} />
    </div>
  );
};
