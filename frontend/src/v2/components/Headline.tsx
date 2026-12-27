import React from "react";
import type { components } from "../../api/schema";
import { InfoTip } from "../../components/common/InfoTip";
import { QualityBadge } from "../../components/common/QualityBadge";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button } from "../../components/ui";
import { RefreshCw, Upload } from "../../components/ui/icons";
import type { ScopedReport } from "../../hooks/useScopedReport";
import { formatDayMonth } from "../../lib/istDate";
import type { OverviewNavigate } from "../../lib/overview";
import { screenText } from "../../lib/privacy";
import { CONTRIBUTIONS_CARD_ID, REALIZED_CARD_ID } from "./cards";
import { RealizedMoney } from "./RealizedMoney";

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
  children: React.ReactNode;
}> = ({ label, tip, onDetails, children }) => (
  <div role="group" aria-label={label} className="min-w-0 space-y-0.5 py-3 pr-3">
    <div className="flex min-h-7 flex-wrap items-center gap-x-2">
      <span className="flex items-center gap-1 text-sm font-semibold text-ink-muted">
        {label}
        {tip}
      </span>
      {onDetails && (
        <Button variant="link" size="sm" aria-label={`${label}: details`} onClick={onDetails}>
          Details
        </Button>
      )}
    </div>
    {children}
  </div>
);

/** A tile's figures once its own report has loaded. */
function Loaded<T>({
  report,
  children,
}: {
  report: ScopedReport<T>;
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
  return <>{children(report.data)}</>;
}

const SoldTile: React.FC<{ data: RealizedProfitResponse; privacy: boolean }> = ({ data, privacy }) => {
  const row = data.total?.row;
  if (!row) return <p className="text-sm text-ink-muted">Nothing sold yet under this filter.</p>;
  const thisYear = row.by_fy[data.current_fy];
  const unknown = row.lifetime.inr.unknown_count;
  return (
    <>
      <Figure>
        <RealizedMoney period={row.lifetime} currency={row.native_currency} privacy={privacy} />
      </Figure>
      <div className="text-sm text-ink-muted">
        This year (FY {data.current_fy}):{" "}
        {thisYear ? (
          <RealizedMoney period={thisYear} currency={row.native_currency} privacy={privacy} />
        ) : (
          "no sales"
        )}
      </div>
      <p className="text-sm text-ink-muted">Already sold (realized), all years, before tax</p>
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
          <p className="text-sm text-ink-muted">
            SIP <Money value={split.sip} privacy={privacy} /> · lump sum{" "}
            <Money value={split.lump_sum} privacy={privacy} />
          </p>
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
          No mutual fund purchases or US bank deposits under this filter. Other purchases aren&apos;t
          counted here.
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

/** Net worth, then what it earned and what went in. */
export const Headline: React.FC<{
  data: OverviewResponse;
  contributions: ScopedReport<ContributionsResponse>;
  realized: ScopedReport<RealizedProfitResponse>;
  privacy: boolean;
  syncing: boolean;
  sampleMode: boolean;
  onNavigate: OverviewNavigate;
  onSyncAll: () => void;
  /** Opens More at one of its cards. */
  onDetails: (cardId: string) => void;
}> = ({
  data,
  contributions,
  realized,
  privacy,
  syncing,
  sampleMode,
  onNavigate,
  onSyncAll,
  onDetails,
}) => {
  const priced = (data.day_change_dates ?? []).map((d) => formatDayMonth(d)).join(", ");
  const money = contributions.data;
  return (
    <section aria-label="Net worth and returns" className="border-t-2 border-ink border-b border-rule pt-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm text-ink-muted">
            Net worth · {data.scope_label} · {formatDayMonth(data.as_of)}
          </p>
          <div className="mt-1 flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <h1 className="font-serif-display text-4xl font-semibold leading-none tracking-tight text-ink sm:text-5xl">
              <Money value={data.net_worth} privacy={privacy} />
            </h1>
            <QualityBadge quality={data.net_worth_quality} subject="Net worth" compact />
          </div>
          <div className="mt-1.5 flex flex-wrap items-baseline gap-x-2 text-sm text-ink-muted">
            <span className="font-semibold">
              <Money
                value={data.day_change}
                privacy={privacy}
                signed
                showArrow
                pct={data.day_change_pct}
              />
            </span>
            <span>
              {data.day_change === null ? "Change today isn't known" : "in a day"} · covers{" "}
              {data.day_change_holdings_count} of {data.holdings_count} holdings
              {priced && `, prices of ${priced}`}
            </span>
            <QualityBadge quality={data.day_change_quality} subject="Change in a day" compact />
          </div>
          {data.us_wallet_value && (
            <p className="mt-0.5 text-sm text-ink-muted">
              Includes <Money value={data.us_wallet_value} privacy={privacy} /> of cash at US brokers, which
              gain and returns leave out.
            </p>
          )}
          {data.pending_bonus_note && (
            <p className="mt-0.5 text-sm text-warning">{screenText(data.pending_bonus_note, privacy)}</p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            icon={<Upload />}
            onClick={() => onNavigate("inbox", { inboxTab: "upload" })}
          >
            Import statements
          </Button>
          <Button
            variant="secondary"
            disabled={syncing || sampleMode}
            title={sampleMode ? "Not available with sample data" : undefined}
            onClick={onSyncAll}
            icon={<RefreshCw className={syncing ? "animate-spin" : undefined} />}
          >
            {syncing ? "Syncing…" : "Sync feeds"}
          </Button>
        </div>
      </div>

      <div className="mt-3 grid grid-cols-1 gap-x-4 border-t border-rule min-[360px]:grid-cols-2 xl:grid-cols-4">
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
          onDetails={realized.data?.total ? () => onDetails(REALIZED_CARD_ID) : undefined}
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
          onDetails={
            money && (money.mutual_funds || money.us_deposits || money.us_deposits_errors.length > 0)
              ? () => onDetails(CONTRIBUTIONS_CARD_ID)
              : undefined
          }
        >
          <Loaded report={contributions}>{(put) => <PutInTile data={put} privacy={privacy} />}</Loaded>
        </Tile>
      </div>
    </section>
  );
};
