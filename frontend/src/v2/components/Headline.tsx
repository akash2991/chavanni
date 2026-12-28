import React from "react";
import type { components } from "../../api/schema";
import { InfoTip } from "../../components/common/InfoTip";
import { QualityBadge } from "../../components/common/QualityBadge";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button } from "../../components/ui";
import type { RangeChoice, RangedReport } from "../hooks/useRangedReport";
import { formatDayMonth } from "../../lib/istDate";
import { screenText } from "../../lib/privacy";
import { CONTRIBUTIONS_CARD_ID, REALIZED_CARD_ID } from "./cards";
import { FigureCard } from "./FigureCard";
import { NetWorthParts } from "./NetWorthParts";
import { PanelRange, rangeText } from "./PanelRange";
import { RealizedMoney } from "./RealizedMoney";
import { SplitParts } from "./SplitParts";

type OverviewResponse = components["schemas"]["OverviewResponse"];
type ContributionsResponse = components["schemas"]["ContributionsResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];

const Figure: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="text-lg sm:text-xl font-semibold tabular-nums">{children}</div>
);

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
        <Button variant="link" size="sm" aria-label={`${label}: details`} onClick={onDetails}>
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
  if (!report.data) {
    return (
      <p role="status" className="text-sm text-ink-muted">
        Loading…
      </p>
    );
  }
  return <div className={`space-y-1 ${report.loading ? "opacity-60" : ""}`} aria-busy={report.loading}>{children(report.data)}</div>;
}

const SoldTile: React.FC<{ data: RealizedProfitResponse; privacy: boolean }> = ({ data, privacy }) => {
  const row = data.total?.row;
  if (!row) {
    return (
      <p className="text-sm text-ink-muted">
        {data.range.data_from === null
          ? "Nothing sold yet under this filter."
          : `Nothing sold: ${rangeText(data.range)}`}
      </p>
    );
  }
  const unknown = row.lifetime.inr.unknown_count;
  return (
    <>
      <Figure>
        <RealizedMoney period={row.lifetime} currency={row.native_currency} privacy={privacy} />
      </Figure>
      <p className="text-sm text-ink-muted">{rangeText(data.range)}</p>
      <p className="text-sm text-ink-muted">Already sold (realized), before tax</p>
      {unknown > 0 && (
        <p className="text-sm text-warning">
          {unknown === 1 ? "1 sale is" : `${unknown} sales are`} left out, in full or in part: a cost,
          price or exchange rate isn&apos;t known.
        </p>
      )}
    </>
  );
};

const PutInTile: React.FC<{ data: ContributionsResponse; privacy: boolean }> = ({ data, privacy }) => {
  const { split, us_purchases_without_deposits: withoutDeposits } = data.total;
  const counted = [
    data.mutual_funds && "mutual fund purchases",
    data.us_deposits && "US bank deposits",
  ].filter(Boolean);
  return (
    <>
      {split && (
        <>
          <Figure>
            <Money value={split.total} privacy={privacy} />
          </Figure>
          <SplitParts money={data.total} privacy={privacy} />
          <p className="text-sm text-ink-muted">{rangeText(data.range)}</p>
          <p className="text-sm text-ink-muted">Only {counted.join(" and ")}, also for units since sold</p>
          {split.unknown_count > 0 && (
            <p className="text-sm text-warning">
              {split.unknown_count === 1 ? "1 payment has" : `${split.unknown_count} payments have`} no
              known amount and {split.unknown_count === 1 ? "is" : "are"} left out.
            </p>
          )}
        </>
      )}
      {!split && data.us_deposits_errors.length > 0 && (
        <>
          <Figure>
            <Money value={null} privacy={privacy} />
          </Figure>
          <p className="text-sm text-error">
            The total isn&apos;t known: the saved list of US deposits has a problem.
          </p>
        </>
      )}
      {!split && data.us_deposits_errors.length === 0 && (
        <p className="text-sm text-ink-muted">
          No mutual fund purchases or US bank deposits
          {data.range.data_from === null ? " under this filter" : `: ${rangeText(data.range)}`}. Other
          purchases aren&apos;t counted here.
        </p>
      )}
      {withoutDeposits.length > 0 && (
        <p className="text-sm text-warning">
          US purchases aren&apos;t included for {withoutDeposits.join(", ")}: no bank deposits are saved.
        </p>
      )}
    </>
  );
};

/** Net worth, its change in a day, and the two ways to bring it up to date. */
export const NetWorthCard: React.FC<{
  data: OverviewResponse;
  panId: string;
  privacy: boolean;
}> = ({ data, panId, privacy }) => {
  const priced = (data.day_change_dates ?? []).map((d) => formatDayMonth(d)).join(", ");
  return (
    <FigureCard
      strong
      label="Net worth"
      title={`Net worth · ${data.scope_label} · ${formatDayMonth(data.as_of)}`}
      figure={
        <h1 className="py-3 font-serif-display text-4xl font-semibold leading-none tracking-tight 2xl:text-5xl">
          <Money value={data.net_worth} privacy={privacy} />
        </h1>
      }
    >
      <QualityBadge quality={data.net_worth_quality} subject="Net worth" compact />
      <div className="flex flex-wrap items-center gap-x-3 text-lg font-semibold">
        <Money
          value={data.day_change}
          privacy={privacy}
          signed
          showArrow
          pct={data.day_change_pct}
          wrapPct
        />
        <QualityBadge quality={data.day_change_quality} subject="Change in a day" compact />
      </div>
      <p className="text-sm text-ink-muted">
        {data.day_change === null ? "Change today isn't known" : "In a day"} · covers{" "}
        {data.day_change_holdings_count} of {data.holdings_count} holdings
        {priced && `, prices of ${priced}`}
      </p>
      <NetWorthParts data={data} panId={panId} privacy={privacy} />
      {data.pending_bonus_note && (
        <p className="text-sm text-warning">{screenText(data.pending_bonus_note, privacy)}</p>
      )}
    </FigureCard>
  );
};

/** What the money earned, and what went in. */
export const Returns: React.FC<{
  data: OverviewResponse;
  contributions: RangedReport<ContributionsResponse>;
  realized: RangedReport<RealizedProfitResponse>;
  privacy: boolean;
  /** Opens More at one of its cards. */
  onDetails: (cardId: string) => void;
}> = ({ data, contributions, realized, privacy, onDetails }) => {
  const money = contributions.data;
  return (
    <section
      aria-label="Returns"
      className="grid grid-cols-1 gap-3 sm:grid-cols-2 min-[1440px]:grid-cols-4"
    >
      <Tile label="Gain on what you hold">
        <Figure>
          <Money
            value={data.total_gain}
            privacy={privacy}
            signed
            showArrow
            pct={data.total_gain_pct}
            wrapPct
          />
        </Figure>
        <p className="text-sm text-ink-muted">
          Not sold yet (unrealized), on <Money value={data.total_invested} privacy={privacy} /> paid
          {Number(data.bonus_stripping_adjustment ?? "0") > 0 && (
            <>
              , with a tax adjustment of{" "}
              <Money value={data.bonus_stripping_adjustment} privacy={privacy} />
            </>
          )}
        </p>
        {data.fd_snapshot_value && (
          <p className="text-sm text-ink-muted">
            Leaves out <Money value={data.fd_snapshot_value} privacy={privacy} /> in fixed deposits with
            only a balance
          </p>
        )}
        <QualityBadge quality={data.gain_quality} subject="Gain on what you hold" compact />
      </Tile>
      <Tile
        label="Profit on what you sold"
        range={realized}
        onDetails={realized.data?.range.data_from ? () => onDetails(REALIZED_CARD_ID) : undefined}
      >
        <Loaded report={realized}>{(sold) => <SoldTile data={sold} privacy={privacy} />}</Loaded>
      </Tile>
      <Tile label="Return on your money (XIRR)" tip={<InfoTip term="XIRR" />}>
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
        {data.xirr_excluded_count > 0 && (
          <p className="text-sm text-ink-muted">
            {data.xirr_excluded_count} {data.xirr_excluded_count === 1 ? "holding" : "holdings"} left out
          </p>
        )}
        <QualityBadge quality={data.xirr_quality} subject="XIRR" compact />
      </Tile>
      <Tile
        label="Money put in"
        range={contributions}
        onDetails={
          money && (money.range.data_from || money.us_deposits_errors.length > 0)
            ? () => onDetails(CONTRIBUTIONS_CARD_ID)
            : undefined
        }
      >
        <Loaded report={contributions}>{(put) => <PutInTile data={put} privacy={privacy} />}</Loaded>
      </Tile>
    </section>
  );
};
