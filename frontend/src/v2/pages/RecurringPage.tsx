import React, { useCallback, useState } from "react";
import type { components } from "../../api/schema";
import { EmptyState } from "../../components/common/EmptyState";
import { Button, Card } from "../../components/ui";
import { formatDayMonth } from "../../lib/istDate";
import { FigureCard } from "../components/FigureCard";
import { FilesLink } from "../components/FilesLink";
import { LoadError } from "../components/LoadError";
import { Rupees } from "../components/bank/bankShared";
import { digitsHidden } from "../components/bank/bankText";
import { DecisionNotice } from "../components/bank/DecisionNotice";
import { useDecisions } from "../components/bank/useDecisions";
import { AddPayment } from "../components/recurring/AddPayment";
import { DueMonths, FloorSplit } from "../components/recurring/FloorCharts";
import { Items, Maybe, Past } from "../components/recurring/Items";
import type { Recurring } from "../components/recurring/recurringText";
import { useLoaded } from "../hooks/useLoaded";

type Cost = components["schemas"]["RecurringCostDto"];

const CostLine: React.FC<{ name: string; cost: Cost | null; privacy: boolean }> = ({ name, cost, privacy }) => (
  <div className="flex flex-wrap items-baseline justify-between gap-x-3">
    <dt>{name}</dt>
    <dd className="font-semibold tabular-nums"><Rupees value={cost?.monthly ?? null} privacy={privacy} whole /></dd>
  </div>
);

/** The least a month costs, and what it leaves out. */
const FloorCard: React.FC<{ data: Recurring; privacy: boolean }> = ({ data, privacy }) => {
  const names = (accounts: Recurring["behind"]) =>
    accounts.map((b) => `${b.owner_label}, ${digitsHidden(b.account, privacy)} (${formatDayMonth(b.statements_end)})`);
  return (
    <FigureCard
      strong
      className="h-full"
      label="Minimum a month"
      figure={
        <div className="py-2">
          <div className="font-serif-display text-3xl font-semibold leading-none tracking-tight 2xl:text-4xl">
            <Rupees value={data.total?.monthly ?? null} privacy={privacy} whole />
          </div>
          <p className="pt-2 text-sm">
            <Rupees value={data.total?.yearly ?? null} privacy={privacy} whole /> a year
          </p>
        </div>
      }
    >
      {data.total === null && <p className="text-sm">No payment repeats often enough to count yet.</p>}
      <dl className="space-y-1">
        <CostLine name="Must pay" cost={data.committed} privacy={privacy} />
        <CostLine name="Regular" cost={data.regular} privacy={privacy} />
      </dl>
      {data.card && (
        <div className="mt-2 border-t border-rule pt-2 text-sm">
          <p className="flex flex-wrap items-baseline justify-between gap-x-3">
            <span>Card bills, average</span>
            <span className="tabular-nums"><Rupees value={data.card.monthly} privacy={privacy} whole /></span>
          </p>
          <p className="text-ink-muted">
            Not counted. The minimum is probably higher until card statements are added.
          </p>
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
  const [refreshToken, setRefreshToken] = useState(0);
  const changed = useCallback(() => setRefreshToken((n) => n + 1), []);
  const decisions = useDecisions(changed);
  const query = owner ? `?${new URLSearchParams({ owner })}` : "";
  const { data, failed, retry } = useLoaded<Recurring>(`/api/bank/recurring${query}`, refreshToken);
  const committed = new Set(data?.groups.filter((g) => g.committed).map((g) => g.group));
  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold tracking-tight">Recurring</h1>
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
            <FloorCard data={data} privacy={privacy} />
            {data.items.length > 0 && <FloorSplit data={data} themeKey={themeKey} privacy={privacy} />}
          </div>
          {data.items.length > 0 && <DueMonths data={data} themeKey={themeKey} privacy={privacy} />}
          <Maybe items={data.maybe} privacy={privacy} decisions={decisions} />
          <Items title="Must pay" items={data.items.filter((i) => committed.has(i.group))} privacy={privacy} decisions={decisions} />
          <Items title="Regular" items={data.items.filter((i) => !committed.has(i.group))} privacy={privacy} decisions={decisions} />
          <Past title="Stopped" items={data.stopped} privacy={privacy} />
          <AddPayment owner={owner} privacy={privacy} decisions={decisions} />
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
        </>
      )}
      <DecisionNotice decisions={decisions} />
    </div>
  );
};
