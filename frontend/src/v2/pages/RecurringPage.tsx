import React, { useCallback, useState } from "react";
import type { components } from "../../api/schema";
import { EmptyState } from "../../components/common/EmptyState";
import { Button, Card, SegmentedControl } from "../../components/ui";
import { formatDayMonth } from "../../lib/istDate";
import { FigureCard } from "../components/FigureCard";
import { FilesLink } from "../components/FilesLink";
import { LoadError } from "../components/LoadError";
import { Rupees } from "../components/bank/bankShared";
import { digitsHidden } from "../components/bank/bankText";
import { DecisionNotice } from "../components/bank/DecisionNotice";
import { useDecisions } from "../components/bank/useDecisions";
import { AddPayment } from "../components/recurring/AddPayment";
import { ByCard } from "../components/recurring/ByCard";
import { DueMonths, FloorSplit } from "../components/recurring/FloorCharts";
import { Items, Maybe, Past } from "../components/recurring/Items";
import { costIn, type Recurring, savedUnit, saveUnit, type Unit, UNIT_TEXT } from "../components/recurring/recurringText";
import { PlanBlock } from "../components/planning/PlanBlock";
import { useLoaded } from "../hooks/useLoaded";
import { SectionStrip } from "../components/SectionStrip";
import { useSection } from "../lib/section";

const PARTS = ["months", "must", "regular", "confirm", "other"] as const;

type Cost = Pick<components["schemas"]["RecurringCostDto"], "monthly" | "yearly">;

const CostLine: React.FC<{ name: string; cost: Cost | null; unit: Unit; privacy: boolean }> = ({ name, cost, unit, privacy }) => (
  <div className="flex flex-wrap items-baseline justify-between gap-x-3">
    <dt>{name}</dt>
    <dd className="font-semibold tabular-nums"><Rupees value={cost && costIn(cost, unit)} privacy={privacy} whole /></dd>
  </div>
);

/** The least a year costs, its share of a month, and what it leaves out. */
const FloorCard: React.FC<{ data: Recurring; unit: Unit; privacy: boolean }> = ({ data, unit, privacy }) => {
  const other = unit === "year" ? "month" : "year";
  const names = (accounts: Recurring["behind"]) =>
    accounts.map((b) => `${b.owner_label}, ${digitsHidden(b.account, privacy)} (${formatDayMonth(b.statements_end)})`);
  return (
    <FigureCard
      strong
      className="h-full"
      label={`Minimum ${UNIT_TEXT[unit]}`}
      figure={
        <div className="py-2">
          <div className="font-serif-display text-3xl font-semibold leading-none tracking-tight 2xl:text-4xl">
            <Rupees value={data.total && costIn(data.total, unit)} privacy={privacy} whole />
          </div>
          <p className="pt-2 text-sm">
            <Rupees value={data.total && costIn(data.total, other)} privacy={privacy} whole /> {UNIT_TEXT[other]}
          </p>
        </div>
      }
    >
      {data.total === null && <p className="text-sm">No payment repeats often enough to count yet.</p>}
      <dl className="space-y-1">
        <CostLine name="Must pay" cost={data.committed} unit={unit} privacy={privacy} />
        <CostLine name="Regular" cost={data.regular} unit={unit} privacy={privacy} />
      </dl>
      {(data.card || data.by_card_cost) && (
        <div className="mt-2 space-y-1 border-t border-rule pt-2 text-sm">
          <p className="text-ink-muted">Not counted, so the minimum is probably higher</p>
          <dl className="space-y-1">
          {data.by_card_cost && <CostLine name="May be paid by card" cost={data.by_card_cost} unit={unit} privacy={privacy} />}
          {data.card && <CostLine name="Card bills, average" cost={data.card} unit={unit} privacy={privacy} />}
          </dl>
        </div>
      )}
      {data.behind.length > 0 && (
        <p className="mt-2 text-sm text-warning">Newer statements needed: {names(data.behind).join("; ")}.</p>
      )}
    </FigureCard>
  );
};

/** Everything that is paid again and again, and the least it adds up to. Figures come from the server. */
export const RecurringPage: React.FC<{
  privacy: boolean;
  themeKey: string;
  /** The person or HUF chosen in the header, or "" for the family. */
  owner: string;
}> = ({ privacy, themeKey, owner }) => {
  const [unit, setUnit] = useState(savedUnit);
  const [refreshToken, setRefreshToken] = useState(0);
  const changed = useCallback(() => setRefreshToken((n) => n + 1), []);
  const decisions = useDecisions(changed);
  const query = owner ? `?${new URLSearchParams({ owner })}` : "";
  const { data, failed, retry } = useLoaded<Recurring>(`/api/bank/recurring${query}`, refreshToken);
  const committed = new Set(data?.groups.filter((g) => g.committed).map((g) => g.group));
  const mustPay = data?.items.filter((i) => committed.has(i.group)) ?? [];
  const regular = data?.items.filter((i) => !committed.has(i.group)) ?? [];
  const [part, setPart] = useSection("recurring", PARTS);
  return (
    <div className="space-y-6">
      {/* The tab above names the page, so its title is for screen readers only. */}
      <div className="flex flex-wrap items-center justify-end gap-2">
        <h1 className="sr-only">Recurring</h1>
        <SegmentedControl<Unit>
          label="Show costs"
          size="sm"
          value={unit}
          onValueChange={(next) => {
            setUnit(next);
            saveUnit(next);
          }}
          items={[{ value: "year", label: "Per year" }, { value: "month", label: "Per month" }]}
        />
      </div>
      {failed && <LoadError title="Recurring payments couldn't be loaded" message={failed} onRetry={retry} />}
      {!data && !failed && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {data && !data.has_statements && (
        <EmptyState title="No bank statements yet" action={<FilesLink tab="bank" />}>
          Rent, EMIs, insurance and bills are found in bank statements.
        </EmptyState>
      )}
      {data?.has_statements && (
        <>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
            <FloorCard data={data} unit={unit} privacy={privacy} />
            {data.items.length > 0 && <FloorSplit data={data} unit={unit} themeKey={themeKey} privacy={privacy} />}
          </div>
          <SectionStrip
            level="inner"
            label="Parts of Recurring"
            current={part}
            onChoose={setPart}
            items={[
              { value: "months", label: "By month" },
              { value: "must", label: "Must pay", count: mustPay.length },
              { value: "regular", label: "Regular", count: regular.length },
              { value: "confirm", label: "To confirm", count: data.maybe.length + data.by_card.length },
              { value: "other", label: "Stopped and add", count: data.stopped.length + data.dismissed.length },
            ]}
          />
          {part === "months" && <PlanBlock place="recurring" privacy={privacy} />}
          {part === "months" && data.items.length > 0 && <DueMonths data={data} themeKey={themeKey} privacy={privacy} />}
          {part === "confirm" && <ByCard data={data} unit={unit} privacy={privacy} decisions={decisions} />}
          {part === "confirm" && <Maybe items={data.maybe} unit={unit} privacy={privacy} decisions={decisions} />}
          {part === "confirm" && data.maybe.length + data.by_card.length === 0 && <p className="text-sm text-ink-muted">Nothing waits for your answer.</p>}
          {part === "must" && <Items title="Must pay" items={mustPay} unit={unit} privacy={privacy} decisions={decisions} />}
          {part === "regular" && <Items title="Regular" items={regular} unit={unit} privacy={privacy} decisions={decisions} />}
          {part === "other" && <Past title="Stopped" items={data.stopped} privacy={privacy} />}
          {part === "other" && <AddPayment owner={owner} privacy={privacy} decisions={decisions} />}
          {part === "other" && (
          <Past
            title="Not recurring"
            items={data.dismissed}
            privacy={privacy}
            action={(i) => (
              <Button
                variant="link"
                size="sm"
                disabled={decisions.busy}
                onClick={() => void decisions.answerRecurring({ txn_id: i.id, kind: null }, "Your answer is taken back.")}
              >
                Take back
              </Button>
            )}
          />
          )}
        </>
      )}
      <DecisionNotice decisions={decisions} />
    </div>
  );
};
