import React from "react";
import type { components } from "../../api/schema";
import type { ScopedReport } from "../../hooks/useScopedReport";
import { Money } from "../money/Money";
import { Button } from "../ui";
import { RealizedMoney } from "./RealizedMoney";
import { SplitParts } from "./SplitParts";

type ContributionsResponse = components["schemas"]["ContributionsResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];

export const CONTRIBUTIONS_CARD_ID = "sip-and-lump-sum";
export const REALIZED_CARD_ID = "realized-profit";

function showCard(id: string) {
  const card = document.getElementById(id);
  card?.scrollIntoView?.({ block: "start" });
  card?.focus({ preventScroll: true });
}

const Tile: React.FC<{
  label: string;
  cardId: string;
  report: ScopedReport<unknown>;
  /** Whether the detailed card below has anything to show. */
  hasCard: boolean;
  className: string;
  children: React.ReactNode;
}> = ({ label, cardId, report, hasCard, className, children }) => (
  <div role="group" aria-label={label} className={`py-3 min-w-0 border-rule ${className}`}>
    <div className="flex items-center justify-between gap-2">
      <span className="font-label text-2xs label-case tracking-label text-ink-muted">{label}</span>
      {(hasCard || report.failed) && (
        <Button
          variant="link"
          size="sm"
          aria-label={`${label}: details`}
          onClick={() => showCard(cardId)}
        >
          Details ↓
        </Button>
      )}
    </div>
    {report.failed ? (
      <p className="mt-1 text-sm text-error">Couldn&apos;t be loaded. Details has Try again.</p>
    ) : report.data ? (
      <div className="mt-1 space-y-1">{children}</div>
    ) : (
      <p role="status" className="mt-1 text-sm text-ink-muted">
        Loading…
      </p>
    )}
  </div>
);

const RealizedTile: React.FC<{ data: RealizedProfitResponse; privacy: boolean }> = ({
  data,
  privacy,
}) => {
  const row = data.total?.row;
  if (!row) return <p className="text-sm text-ink-muted">Nothing sold under this filter.</p>;
  const thisYear = row.by_fy[data.current_fy];
  const unknown = row.lifetime.inr.unknown_count;
  return (
    <>
      <div className="text-2xl font-semibold tabular-nums">
        <RealizedMoney period={row.lifetime} currency={row.native_currency} privacy={privacy} />
      </div>
      <div className="flex flex-wrap items-baseline gap-x-1.5 text-sm">
        <span className="text-ink-muted">This year (FY {data.current_fy})</span>
        {thisYear ? (
          <span className="font-semibold">
            <RealizedMoney period={thisYear} currency={row.native_currency} privacy={privacy} />
          </span>
        ) : (
          <span className="text-ink-muted">no sales</span>
        )}
      </div>
      <p className="text-sm text-ink-muted">Lifetime profit on what was sold, before tax.</p>
      {unknown > 0 && (
        <p className="text-sm text-warning">
          {unknown === 1 ? "1 sale is" : `${unknown} sales are`} left out, in full or in part.
        </p>
      )}
    </>
  );
};

const NewMoneyTile: React.FC<{ data: ContributionsResponse; privacy: boolean }> = ({
  data,
  privacy,
}) => {
  const { split, us_purchases_without_deposits: withoutDeposits } = data.total;
  const counted = [
    data.mutual_funds && "mutual fund purchases",
    data.us_deposits && "US bank deposits",
  ].filter(Boolean);
  return (
    <>
      {split && (
        <>
          <div className="text-2xl font-semibold tabular-nums">
            <Money value={split.total} privacy={privacy} />
          </div>
          <SplitParts money={data.total} privacy={privacy} />
          <p className="text-sm text-ink-muted">
            Counts {counted.join(" and ")}, including money since withdrawn or units sold. The
            invested figure above is only the cost of what you still hold.
          </p>
          {split.sip_by_pattern_count > 0 && (
            <p className="text-sm text-ink-muted">
              <Money value={split.sip_by_pattern} privacy={privacy} /> of the SIP figure is an
              estimate from repeated payments.
            </p>
          )}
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
          <div className="text-2xl font-semibold">
            <Money value={null} privacy={privacy} />
          </div>
          <p className="text-sm text-error">
            The total isn&apos;t known: the saved list of US deposits has a problem.
          </p>
        </>
      )}
      {!split && data.us_deposits_errors.length === 0 && (
        <p className="text-sm text-ink-muted">
          No mutual fund purchases or US bank deposits under this filter. Other purchases
          aren&apos;t counted here.
        </p>
      )}
      {withoutDeposits.length > 0 && (
        <p className="text-sm text-warning">
          US purchases aren&apos;t included for {withoutDeposits.join(", ")}: no bank deposits are
          saved.
        </p>
      )}
    </>
  );
};

/** What sales made and how much money went in, at the top of Summary. */
export const OverviewMoneyStrip: React.FC<{
  contributions: ScopedReport<ContributionsResponse>;
  realized: ScopedReport<RealizedProfitResponse>;
  privacy: boolean;
}> = ({ contributions, realized, privacy }) => {
  const money = contributions.data;
  return (
    <div className="cv-stats grid grid-cols-1 sm:grid-cols-2 border-t border-rule">
      <Tile
        label="Realized profit"
        cardId={REALIZED_CARD_ID}
        report={realized}
        hasCard={!!realized.data?.total}
        className="border-b sm:border-b-0 sm:border-r sm:pr-5"
      >
        {realized.data && <RealizedTile data={realized.data} privacy={privacy} />}
      </Tile>
      <Tile
        label="Money put in"
        cardId={CONTRIBUTIONS_CARD_ID}
        report={contributions}
        hasCard={
          !!money &&
          !!(money.mutual_funds || money.us_deposits || money.us_deposits_errors.length > 0)
        }
        className="sm:pl-5"
      >
        {money && <NewMoneyTile data={money} privacy={privacy} />}
      </Tile>
    </div>
  );
};
