import React, { Suspense } from "react";
import type { components } from "../../api/schema";
import { InfoTip } from "../../components/common/InfoTip";
import { ReturnBadge } from "../../components/money/Money";
import { Button } from "../../components/ui";
import { useLoaded } from "../hooks/useLoaded";
import type { RangeChoice, RangedReport } from "../hooks/useRangedReport";
import { formatDayMonth } from "../../lib/istDate";
import { screenText } from "../../lib/privacy";
import { hasIndex } from "../lib/buckets";
import { rupeeText, useCurrency } from "../lib/currency";
import { lazyPage } from "../lib/lazyPage";
import { CONTRIBUTIONS_CARD_ID, REALIZED_CARD_ID } from "./cards";
import { Figure, FigureCard, Part } from "./FigureCard";
import { AfterLoans, besidesHoldings, sinceOldBalances } from "./NetWorthParts";
import { ShortMoney } from "./money/ShortMoney";
import { IfInNifty } from "./IfInNifty";
import { OneMark } from "./OneMark";
import { PanelRange } from "./PanelRange";

type OverviewResponse = components["schemas"]["OverviewResponse"];
type ContributionsResponse = components["schemas"]["ContributionsResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];

const XIRR_TIP = "Annualised return on your money, weighted by the dates and amounts of each cashflow.";
export const NIFTY_TIP =
  "If invested in Nifty 50 puts the same amounts on the same dates into Nifty 50 TRI (dividends reinvested) and compares the result with the value counted in XIRR.";

const Tile: React.FC<{
  label: string;
  tip?: React.ReactNode;
  onDetails?: () => void;
  range?: RangeChoice;
  children: React.ReactNode;
}> = ({ label, tip, onDetails, range, children }) => (
  <FigureCard
    label={label}
    control={range && <PanelRange of={label} range={range} />}
    tip={tip}
    action={
      onDetails && (
        <Button variant="link" size="sm" className="min-h-6!" aria-label={`${label}: details`} onClick={onDetails}>
          Details
        </Button>
      )
    }
  >
    {children}
  </FigureCard>
);

/** A tile's figures once its own report has loaded. */
function Loaded<T>({
  report,
  children,
}: {
  report: RangedReport<T>;
  children: (data: T) => React.ReactNode;
}) {
  if (report.failed) {
    return (
      <div role="alert" className="text-sm text-error">
        Couldn&apos;t be loaded.{" "}
        <Button variant="link" size="sm" onClick={report.retry}>
          Try again
        </Button>
      </div>
    );
  }
  const loading = (
    <p role="status" className="text-sm text-ink-muted">
      Loading…
    </p>
  );
  if (!report.data) return loading;
  return (
    <div className={`space-y-1 ${report.loading ? "opacity-60" : ""}`} aria-busy={report.loading}>
      <Suspense fallback={loading}>{children(report.data)}</Suspense>
    </div>
  );
}

// Their figures come later than the page, so what draws them does too.
const SoldTile = lazyPage(() => import("./ReturnTiles").then((m) => ({ default: m.SoldTile })));
const PutInTile = lazyPage(() => import("./ReturnTiles").then((m) => ({ default: m.PutInTile })));
for (const tile of [SoldTile, PutInTile]) void tile.loadFile().catch(() => undefined);

/** Only prices of this very day make the change today's. */
export const changedToday = (data: OverviewResponse) =>
  (data.day_change_dates ?? []).length > 0 && data.day_change_dates!.every((d) => d === data.as_of);

/** What the change in a day covers, for a mark. */
export function dayChangeNote(data: OverviewResponse): string {
  if (data.day_change === null) return "Not known: no holding has prices for two days to compare.";
  const priced = (data.day_change_dates ?? []).map((d) => formatDayMonth(d)).join(", ");
  const covers = `It covers ${data.day_change_holdings_count} of ${data.holdings_count} ${data.holdings_count === 1 ? "holding" : "holdings"}`;
  const rest = data.day_change_holdings_count < data.holdings_count ? " The rest don't have prices for two days to compare." : "";
  return `${covers}${priced && `, at prices of ${priced}`}.${rest}`;
}

/** The colour behind the change in a day. The arrow and sign say the same. */
const changeTone = (change: string | null) =>
  Number(change ?? 0) === 0 ? "" : `rounded-badge px-2 py-0.5 ${Number(change) > 0 ? "bg-gain-soft" : "bg-loss-soft"}`;

/** Net worth, its change in a day, and what the money earned. */
export const NetWorthCard: React.FC<{
  data: OverviewResponse;
  bucket: string;
  panId: string;
  privacy: boolean;
}> = ({ data, bucket, panId, privacy }) => {
  const view = useCurrency();
  const sinceOld = useLoaded<components["schemas"]["NetWorthNotesResponse"]>(
    data.bank?.old_value ? `/api/net-worth-notes${panId ? `?pan_id=${encodeURIComponent(panId)}` : ""}` : null,
    data
  );
  return (
    <FigureCard
      strong
      label="Net worth"
      title={`Net worth · ${data.scope_label} · ${formatDayMonth(data.as_of)}`}
      figure={
        <h1 className="py-3 font-serif-display text-4xl font-semibold leading-none tracking-tight 2xl:text-5xl">
          <ShortMoney reach value={data.net_worth} privacy={privacy} />
        </h1>
      }
    >
      <AfterLoans data={data} privacy={privacy} />
      <div className="flex flex-wrap items-center gap-x-2 text-md font-semibold">
        <span className={changeTone(data.day_change)}>
          <ShortMoney
            reach
            value={data.day_change}
            privacy={privacy}
            signed
            showArrow
            pct={data.day_change_pct}
            wrapPct
          />
        </span>
        <span className="text-sm font-normal text-ink-muted">
          {data.day_change === null ? "Change in a day isn't known" : changedToday(data) ? "today" : "in a day"}
        </span>
        <OneMark
          subject="net worth and its change in a day"
          figures={[
            { of: "net worth", quality: data.net_worth_quality },
            { of: "the change in a day", quality: data.day_change_quality },
          ]}
          privacy={privacy}
          notes={[
            data.holdings_count > 0 && {
              label: "Net worth",
              note: `Holdings, bank money, and cash at US brokers and in hand${data.loans ? ", less loans" : ""}.`,
            },
            data.holdings_count > 0 && { label: "Change in a day", note: dayChangeNote(data) },
            ...besidesHoldings(data, privacy, view),
            ...sinceOldBalances(sinceOld.data, sinceOld.failed !== null, privacy, view),
          ]}
        />
      </div>
      {data.pending_bonus_note && (
        <p className="text-sm text-warning">{screenText(data.pending_bonus_note, privacy)}</p>
      )}
      <Returns data={data} bucket={bucket} privacy={privacy} />
    </FigureCard>
  );
};

interface TileProps<T> {
  report: RangedReport<T>;
  privacy: boolean;
  /** Opens More at one of its cards. */
  onDetails: (cardId: string) => void;
}

const Sold: React.FC<TileProps<RealizedProfitResponse>> = ({ report, privacy, onDetails }) => (
  <Tile
    label="Realized profit and loss"
    range={report}
    onDetails={report.data?.range.data_from ? () => onDetails(REALIZED_CARD_ID) : undefined}
  >
    <Loaded report={report}>{(sold) => <SoldTile data={sold} privacy={privacy} />}</Loaded>
  </Tile>
);

const PutIn: React.FC<TileProps<ContributionsResponse>> = ({ report, privacy, onDetails }) => {
  const money = report.data;
  return (
    <Tile
      label="Money put in"
      range={report}
      onDetails={
        money && (money.range.data_from || money.us_deposits_errors.length > 0)
          ? () => onDetails(CONTRIBUTIONS_CARD_ID)
          : undefined
      }
    >
      <Loaded report={report}>{(put) => <PutInTile data={put} privacy={privacy} />}</Loaded>
    </Tile>
  );
};

/** What the money earned: under net worth, in its card. */
const Returns: React.FC<{ data: OverviewResponse; bucket: string; privacy: boolean }> = ({ data, bucket, privacy }) => {
  const view = useCurrency();
  return (
    <section aria-label="Returns" className="grid grid-cols-1 gap-3 pt-2 sm:grid-cols-2 lg:grid-cols-1">
      <Part label="Gain on what you hold">
        <Figure>
          <ShortMoney
            reach
            value={data.total_gain}
            privacy={privacy}
            signed
            showArrow
            pct={data.total_gain_pct}
            wrapPct
          />
        </Figure>
        <p className="text-sm text-ink-muted">
          Not sold yet (unrealized)
          {data.gain_cost !== null && (
            <>
              , on <ShortMoney reach value={data.gain_cost} privacy={privacy} /> paid
            </>
          )}
          {Number(data.bonus_stripping_adjustment ?? "0") > 0 && (
            <>
              , with a tax adjustment of{" "}
              <ShortMoney reach value={data.bonus_stripping_adjustment} privacy={privacy} />
            </>
          )}
        </p>
        <OneMark
          subject="gain on what you hold"
          figures={[{ of: "gain", quality: data.gain_quality }]}
          privacy={privacy}
          notes={[
            data.fd_snapshot_value && {
              label: "Fixed deposits with only a balance",
              note: `${rupeeText(data.fd_snapshot_value, privacy, view)} in them is left out.`,
            },
          ]}
        />
      </Part>
      <Part label="Return on your money (XIRR)" tip={<InfoTip term="XIRR" explanation={hasIndex(bucket) ? `${XIRR_TIP}\n\n${NIFTY_TIP}` : XIRR_TIP} />}>
        <Figure>
          <ReturnBadge kind="XIRR" ratePct={data.xirr_pct} annualised={data.xirr_annualised} compact />
        </Figure>
        <p className="text-sm text-ink-muted">
          {data.xirr_multi_root_warning
            ? "These cashflows allow more than one answer, so don't rely on it"
            : data.xirr_annualised
              ? "Per year, counting when each amount went in"
              : "Since the first purchase, counting when each amount went in"}
        </p>
        {hasIndex(bucket) && <IfInNifty compared={data.benchmark_equivalent} privacy={privacy} />}
        <OneMark
          subject="XIRR"
          figures={[{ of: "XIRR", quality: data.xirr_quality }]}
          privacy={privacy}
          notes={[
            data.xirr_excluded_count > 0 && {
              label: "Left out",
              note: `${data.xirr_excluded_count} ${data.xirr_excluded_count === 1 ? "holding" : "holdings"}.`,
            },
          ]}
        />
      </Part>
    </section>
  );
};

/** Whether anything ever went in that is counted as SIP or lump sum, or whether that can't be told. */
export const hasPutIn = ({ data, failed }: RangedReport<ContributionsResponse>) =>
  failed !== null ||
  (data !== null &&
    (data.range.data_from !== null ||
      data.us_deposits_errors.length > 0 ||
      data.total.us_purchases_without_deposits.length > 0));

/** What sales made and what went in, beside a chart. A type with neither has no card for it. */
export const SoldAndPutIn: React.FC<{
  contributions: RangedReport<ContributionsResponse>;
  realized: RangedReport<RealizedProfitResponse>;
  privacy: boolean;
  onDetails: (cardId: string) => void;
}> = ({ contributions, realized, privacy, onDetails }) => {
  const sold = realized.data?.range.data_from !== null;
  const putIn = contributions.data === null || hasPutIn(contributions);
  if (!sold && !putIn) return null;
  return (
    <section aria-label="Sold and put in" className="grid grid-cols-1 content-start gap-3 sm:grid-cols-2 lg:grid-cols-1">
      {sold && <Sold report={realized} privacy={privacy} onDetails={onDetails} />}
      {putIn && <PutIn report={contributions} privacy={privacy} onDetails={onDetails} />}
    </section>
  );
};
