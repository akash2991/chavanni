import React, { useState } from "react";
import { EmptyState } from "../../../components/common/EmptyState";
import { FilesLink } from "../../../components/common/FilesLink";
import { Money } from "../../../components/money/Money";
import { Badge, Button, Callout, Card, SegmentedControl } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { sourceKindLabel } from "../../../lib/sourceLabels";
import { formatUnits, unitsText } from "../../../lib/units";
import type { ReconcilePageProps } from "../../../pages/ReconcilePage";
import { count } from "../bank/bankText";
import { Fact, FigureCard } from "../FigureCard";
import { Pager } from "../Pager";
import { Fold } from "./Fold";

type Row = ReconcilePageProps["rows"][number];
type Filter = "all" | "mismatch" | "match" | "can't compare";

const PAGE_SIZE = 15;
const ORDER = ["mismatch", "can't compare", "match"];

const UnitsRow: React.FC<{ row: Row; privacy: boolean; onFix: (row: Row) => void }> = ({ row: r, privacy, onFix }) => {
  const diff = Number(r.diff_units);
  const mismatch = r.status === "mismatch";
  const hints = [r.corporate_action_hint, r.outside_broker_hint].filter(Boolean);
  return (
    <li className="border-t border-rule first:border-t-0">
      <Fold
        title={r.instrument_name}
        detail={`${r.account_label} · ${formatDayMonth(r.as_of)}`}
        end={
          mismatch ? (
            <span className="font-semibold text-loss tabular-nums">
              {diff > 0 ? "▲ +" : "▼ −"}
              {unitsText(Math.abs(diff))}
              <span className="sr-only"> mismatch</span>
            </span>
          ) : r.status === "match" ? (
            <Badge tone="gain">Matches</Badge>
          ) : (
            <Badge tone="neutral">Can&apos;t compare</Badge>
          )
        }
      >
        <div className="space-y-2 px-3 py-2.5 text-sm sm:px-4">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4">
            <Fact name="Statement units">{formatUnits(r.reported_units, 4)}</Fact>
            <Fact name="Your units">{formatUnits(r.computed_units, 4)}</Fact>
            <Fact name="Statement value">
              <Money value={r.reported_value} privacy={privacy} />
            </Fact>
            <Fact name={r.isin ? "ISIN" : "From"}>{r.isin || sourceKindLabel(r.source_kind)}</Fact>
          </dl>
          {(r.breakdown ?? []).map((b, i) => (
            <p key={i} className="text-ink-muted">
              {b.account_label}
              {b.as_of && ` (${formatDayMonth(b.as_of)})`}:{" "}
              {b.reported_units != null && `${formatUnits(b.reported_units, 4)} on the statement, `}
              {formatUnits(b.computed_units, 4)} in your records
            </p>
          ))}
          {r.note && <p className="text-ink-muted">{r.note}</p>}
        </div>
      </Fold>
      {(mismatch || r.transcribed_by_agent || hints.length > 0) && (
        <div className="space-y-1 px-3 pb-2 pl-8 text-sm sm:px-4 sm:pl-10">
          {r.transcribed_by_agent && <Badge tone="warning">Transcribed by an agent</Badge>}
          {hints.map((hint) => (
            <p key={hint} role="note" className="break-words">
              {hint}
            </p>
          ))}
          {mismatch && (
            <Button variant="link" size="sm" aria-label={`Inspect / fix ${r.instrument_name}`} onClick={() => onFix(r)}>
              Inspect / fix →
            </Button>
          )}
        </div>
      )}
    </li>
  );
};

/** Units on fund and demat statements against the units your transactions add up to. */
export const Units: React.FC<ReconcilePageProps> = ({ rows, doubleCounts = [], privacy, onFixOpeningLot }) => {
  const [filter, setFilter] = useState<Filter>("all");
  const [offset, setOffset] = useState(0);
  if (rows.length === 0) {
    return (
      <EmptyState title="Nothing checked yet" action={<FilesLink />}>
        Import a mutual fund statement (CAMS, KFintech or MFCentral) or a CDSL one. Its closing units are
        compared here with the units your transactions add up to. Nothing has been checked yet, so no result
        is good or bad.
      </EmptyState>
    );
  }
  const of = (status: Filter) => rows.filter((r) => status === "all" || r.status === status);
  const found = of(filter).sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
  const at = offset < found.length ? offset : 0;
  const mismatches = of("mismatch").length;
  const unclear = of("can't compare").length;
  const figure = (value: number) => <div className="text-2xl font-semibold tabular-nums">{value.toLocaleString("en-IN")}</div>;
  return (
    <div className="space-y-4">
      <section aria-label="At a glance" className="grid grid-cols-3 gap-3">
        <FigureCard strong label="Match" figure={figure(of("match").length)}>
          <p className="text-sm text-ink-muted">of {rows.length.toLocaleString("en-IN")}</p>
        </FigureCard>
        <FigureCard label="Differ" figure={figure(mismatches)} />
        <FigureCard label="Can't compare" figure={figure(unclear)} />
      </section>
      {doubleCounts.length > 0 && (
        <div role="alert">
          <Callout tone="warning" title={`${count(doubleCounts.length, "holding")} may be counted twice`}>
            The same shares appear as your broker&apos;s trades and again as a depository row. Undo the
            depository import (Inbox → History), then import the file again: it will settle the broker trades
            instead of adding units.
            <ul className="mt-2 space-y-1">
              {doubleCounts.map((d) => (
                <li key={`${d.instrument_id}-${d.depository_event_ids.join("-")}`}>
                  <span className="font-semibold">{d.instrument_name}</span>: {formatUnits(d.units, 4)} units · depository
                  import {d.depository_import_ids.map((i) => `#${i}`).join(", ") || "—"} ·{" "}
                  {d.depository_accounts.join(", ")} vs {d.broker_accounts.join(", ")}
                </li>
              ))}
            </ul>
          </Callout>
        </div>
      )}
      {mismatches > 0 && (
        <p className="text-sm text-ink-muted">
          A difference is mostly a missing opening lot, or a split or bonus that isn&apos;t recorded.
        </p>
      )}
      <SegmentedControl<Filter>
        label="Show rows"
        value={filter}
        onValueChange={(next) => {
          setFilter(next);
          setOffset(0);
        }}
        items={[
          { value: "all", label: "All" },
          { value: "mismatch", label: "Differ" },
          { value: "can't compare", label: "Can't compare" },
          { value: "match", label: "Match" },
        ]}
      />
      {found.length === 0 ? (
        <Card className="p-4 text-sm text-ink-muted">No rows match this filter.</Card>
      ) : (
        <Card>
          <ul aria-label="Units">
            {found.slice(at, at + PAGE_SIZE).map((r) => (
              <UnitsRow
                key={`${r.account_id}-${r.instrument_id}-${r.as_of}-${r.status}`}
                row={r}
                privacy={privacy}
                onFix={onFixOpeningLot}
              />
            ))}
          </ul>
        </Card>
      )}
      <Pager label="Pages of units" offset={at} size={PAGE_SIZE} total={found.length} onOffset={setOffset} />
    </div>
  );
};
