import React from "react";
import type { components } from "../../api/schema";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import { screenText } from "../../lib/privacy";
import type { RangedReport } from "../hooks/useRangedReport";
import { bucketLabel, FUNDS_BUCKET, hasDailyPrices, hasIndex } from "../lib/buckets";
import { rupeeText, useCurrency } from "../lib/currency";
import { rateText } from "../lib/rateText";
import { RUPEES, totalsFor, type Holding } from "./holdingFigures";
import { moneyIn } from "./HoldingsCards";
import { changedToday, dayChangeNote, NIFTY_TIP } from "./Headline";
import { IfInNifty } from "./IfInNifty";
import { ShortMoney } from "./money/ShortMoney";
import { OneMark } from "./OneMark";
import { several } from "./stockMoney/StockView";
import "./typeHeader.css";
import { useOldestDay } from "./UpdatedOn";

type Overview = components["schemas"]["OverviewResponse"];

export interface HeaderFigure {
  name: string;
  value: React.ReactNode;
  note?: React.ReactNode;
}

/** The top of every asset type's page. Its lines have room kept for them, so the page under it stays where it is. */
export const TypeFrame: React.FC<{
  name: string;
  /** What the figures are, for a screen reader. */
  label: string;
  mark?: React.ReactNode;
  figures: HeaderFigure[];
  warning?: React.ReactNode;
}> = ({ name, label, mark, figures, warning }) => (
  <Card role="group" aria-label={label} className="v2-type-header">
    <div className="space-y-2 p-4">
      <div className="flex min-h-7 items-center gap-x-2">
        <h1 className="text-lg font-semibold tracking-tight">{name}</h1>
        {mark}
      </div>
      <dl className="v2-type-figures">
        {figures.map((f) => (
          <div key={f.name} className="min-w-0">
            <dt className="text-sm text-ink-muted">{f.name}</dt>
            <dd>
              <span className="block min-h-10 font-serif-display text-xl leading-10 font-semibold tracking-tight tabular-nums sm:text-2xl sm:leading-10">
                {f.value}
              </span>
              <div className="v2-type-note text-sm text-ink-muted">{f.note}</div>
            </dd>
          </div>
        ))}
      </dl>
      {warning}
    </div>
  </Card>
);

export const Waiting: React.FC = () => (
  <span className="text-ink-muted">
    <span aria-hidden>…</span>
    <span className="sr-only">Loading</span>
  </span>
);

/** What one asset type is worth, cost and earned. The same on each of its tabs. */
export const TypeHeader: React.FC<{
  bucket: string;
  holdings: Holding[];
  summary: components["schemas"]["HoldingsSummaryResponse"] | null;
  /** For the change in a day and XIRR, which come a moment after the holdings. */
  overview: RangedReport<Overview>;
  privacy: boolean;
  onSelectBucket: (bucket: string) => void;
}> = ({ bucket, holdings, summary, overview, privacy, onSelectBucket }) => {
  const view = useCurrency();
  const { data } = overview;
  const totals = totalsFor(holdings, view, summary?.totals);
  const money = moneyIn(totals, privacy);
  const updated = useOldestDay(holdings.map((h) => h.instrument_id));
  const rate = rateText(holdings, view);
  const name = bucketLabel(bucket);
  const fullName = bucket === FUNDS_BUCKET ? "Mutual funds" : name;
  const inRupees = totalsFor(holdings, RUPEES, summary?.totals).invested;
  const partCost = data?.gain_cost != null && inRupees !== null && Math.abs(Number(data.gain_cost) - inRupees) >= 1;
  const nifty = data?.benchmark_equivalent;
  const metals = summary?.under_metals;
  const later = (shown: (data: Overview) => React.ReactNode) =>
    data ? shown(data) : overview.failed ? "—" : <Waiting />;
  return (
    <TypeFrame
      name={fullName}
      label="Totals"
      mark={
        <OneMark
          subject={fullName}
          figures={[
            { of: "value", quality: summary?.market_value_quality },
            { of: "gain", quality: summary?.gain_quality },
            { of: "invested", quality: summary?.invested_quality },
            { of: "the change in a day", quality: data?.day_change_quality },
            { of: "XIRR", quality: data?.xirr_quality },
          ]}
          notes={[
            { label: "Value and gain", note: "Value is at the latest price. Gain is on what you still hold." },
            data && partCost && {
              label: "Gain",
              note: `It is on ${rupeeText(data.gain_cost!, privacy, view)} of what you invested. The rest has no value of its own yet.`,
            },
            Number(data?.bonus_stripping_adjustment ?? "0") > 0 && {
              label: "Tax adjustment",
              note: `Gain has a bonus-stripping adjustment of ${rupeeText(data!.bonus_stripping_adjustment!, privacy, view)}.`,
            },
            holdings.some((h) => h.xirr_left_out_reasons?.includes("fd_snapshot_only")) && {
              label: "Fixed deposits with only a bank balance",
              note: "Invested and gain leave them out.",
            },
            data && holdings.length > 0 && (data.day_change !== null || hasDailyPrices(bucket)) && { label: "Change in a day", note: dayChangeNote(data) },
            {
              label: "XIRR",
              note: `The yearly return on your money, sold holdings included.${data && data.xirr_excluded_count > 0 ? ` It leaves out ${several(data.xirr_excluded_count, "holding")}.` : ""}`,
            },
            hasIndex(bucket) && { label: "If invested in Nifty 50", note: nifty?.reason ?? NIFTY_TIP },
            updated && { label: "Updated", note: updated },
            rate && { label: "Exchange rate", note: rate },
          ]}
          privacy={privacy}
        />
      }
      figures={[
        {
          name: "Value",
          value: <Money value={totals.netWorth} {...money} />,
          note: holdings.length > 0 && later((d) =>
            d.day_change === null ? (
              hasDailyPrices(bucket) && "Change in a day isn't known"
            ) : (
              <>
                <ShortMoney reach value={d.day_change} privacy={privacy} signed showArrow pct={d.day_change_pct} wrapPct />{" "}
                {changedToday(d) ? "today" : "in a day"}
              </>
            )
          ),
        },
        { name: "Invested", value: <Money value={totals.invested} {...money} /> },
        {
          name: "Gain, not sold yet",
          value: <Money value={totals.gain} signed showArrow={totals.gainPct === null} {...money} />,
          note: totals.gainPct !== null && (
            <ReturnBadge kind="TWR" ratePct={String(totals.gainPct)} annualised={false} compact />
          ),
        },
        {
          name: "XIRR",
          value: later((d) => <ReturnBadge kind="XIRR" ratePct={d.xirr_pct} annualised={d.xirr_annualised} compact />),
          note: overview.failed ? (
            <span role="alert">
              Couldn&apos;t be loaded.{" "}
              <Button variant="link" size="sm" onClick={overview.retry}>
                Try again
              </Button>
            </span>
          ) : (
            data && (
              <>
                {data.xirr_multi_root_warning && <p className="text-warning">More than one answer fits</p>}
                {hasIndex(bucket) && <IfInNifty compared={nifty} privacy={privacy} reasonElsewhere />}
              </>
            )
          ),
        },
      ]}
      warning={
        <>
          {metals && (
            <p className="text-sm text-ink-muted">
              Gold and silver {bucket === FUNDS_BUCKET ? "funds" : "ETFs"}, <Money value={metals.inr.value} privacy={privacy} />,
              are under{" "}
              <Button variant="link" size="sm" onClick={() => onSelectBucket("metals")}>{bucketLabel("metals")}</Button>
            </p>
          )}
          {data?.pending_bonus_note && (
            <p className="text-sm text-warning">{screenText(data.pending_bonus_note, privacy)}</p>
          )}
        </>
      }
    />
  );
};
