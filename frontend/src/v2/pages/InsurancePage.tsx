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
import { PlanBlock } from "../components/planning/PlanBlock";
import { SectionStrip } from "../components/SectionStrip";
import { useSection } from "../lib/section";

const PARTS = ["policies", "claims", "payments", "by-hand"] as const;

/** What current policies cost a year, and what that is made of. The same figure as Insurance on the Recurring page. */
const Total: React.FC<{ data: Insurance; owner: string; privacy: boolean }> = ({ data, owner, privacy }) => {
  const [by, setBy] = useState<"type" | "person">("type");
  const many = !owner && data.owners.length > 1;
  const under = owner ? data.policies.filter((p) => p.paper?.also_covers.some((c) => c.id === owner)) : [];
  const parts =
    many && by === "person"
      ? data.owners.map((o) => ({ name: o.owner_label, yearly: o.yearly }))
      : data.types.map((t) => ({ name: typeLabel(t.type), yearly: t.yearly }));
  return (
    <FigureCard
      strong
      className="max-w-2xl"
      label="Premiums a year"
      figure={
        <div className="space-y-2 py-2">
          <div className="font-serif-display text-3xl font-semibold leading-none tracking-tight 2xl:text-4xl">
            <Rupees value={data.total && data.total.yearly} privacy={privacy} whole />
          </div>
          <p className="text-sm">
            {data.total === null ? "No policy with a known premium yet." : `${data.total.count} ${data.total.count === 1 ? "policy" : "policies"}${owner ? ", whoever pays" : ", as counted in Recurring"}.`}
          </p>
          {under.map((p) => (
            <p key={p.paper!.id} className="text-sm">Also covered by {p.paper!.insured_label}&apos;s {typeLabel(p.type).toLowerCase()} policy, not counted here.</p>
          ))}
        </div>
      }
    >
      {many && (
        <SegmentedControl
          label="Split by"
          size="sm"
          value={by}
          onValueChange={setBy}
          items={[{ value: "type", label: "By type" }, { value: "person", label: "By person" }]}
        />
      )}
      {parts.length > 0 && (
        <dl className="space-y-1 pt-1">
          {parts.map((part) => (
            <div key={part.name} className="flex flex-wrap items-baseline justify-between gap-x-3">
              <dt>{part.name}</dt>
              <dd className="font-semibold tabular-nums"><Rupees value={part.yearly} privacy={privacy} whole /></dd>
            </div>
          ))}
        </dl>
      )}
    </FigureCard>
  );
};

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
  const [part, setPart] = useSection("insurance", PARTS);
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
          <Total data={data} owner={owner} privacy={privacy} />
          <SectionStrip
            level="inner"
            label="Parts of Insurance"
            current={part}
            onChoose={setPart}
            items={[
              { value: "policies", label: "Policies", count: data.policies.length },
              { value: "claims", label: "Claims", count: data.claims.length },
              { value: "payments", label: "Payments", count: data.rows.length },
              { value: "by-hand", label: "Entered by hand" },
            ]}
          />
          {part !== "by-hand" && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <SegmentedControl<InsuranceType | "all">
                label="Type of insurance"
                size="sm"
                value={chosen}
                onValueChange={setType}
                items={[{ value: "all", label: "All" }, ...types]}
              />
              {part === "payments" && (
                <SegmentedControl<What> label="What to show" size="sm" value={what} onValueChange={setWhat} items={WHATS} />
              )}
            </div>
          )}
          {part === "policies" && <PlanBlock place="insurance" privacy={privacy} />}
          {part === "policies" && <NeedsType rows={data.needs_type} privacy={privacy} decisions={decisions} />}
          {part === "policies" &&
            types.filter((t) => chosen === "all" || t.value === chosen).map((t) => {
              const own = data.policies.filter((p) => p.type === t.value);
              return (
                <section key={t.value} aria-label={t.label} className="space-y-2">
                  <h2 className="text-lg font-semibold tracking-tight">{t.label}</h2>
                  {own.length > 0 ? (
                    <Policies name={t.label} policies={own} privacy={privacy} decisions={decisions} />
                  ) : (
                    <p className="text-sm text-ink-muted">
                      No {t.value === "lic" ? "LIC" : t.label.toLowerCase()} premium found in the bank statements here. If it is paid by card, add it under Entered by hand.{" "}
                      {!data.has_statements && <FilesLink tab="bank" />}
                    </p>
                  )}
                </section>
              );
            })}
          {part === "policies" && chosen === "all" && unknown.length > 0 && (
            <section aria-label="Type not known" className="space-y-2">
              <h2 className="text-lg font-semibold tracking-tight">Type not known</h2>
              <Policies name="Type not known" policies={unknown} privacy={privacy} decisions={decisions} />
            </section>
          )}
          {part === "claims" && (
            <Claims
              claims={data.claims.filter((c) => chosen === "all" || c.type === chosen)}
              people={data.people} owner={owner} privacy={privacy} decisions={decisions}
            />
          )}
          {part === "payments" && (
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
          )}
          {part === "by-hand" && <ByHand data={data} owner={owner} privacy={privacy} decisions={decisions} />}
        </>
      )}
      <DecisionNotice decisions={decisions} />
    </div>
  );
};
