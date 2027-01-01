import React from "react";
import type { components } from "../../api/schema";
import { InfoTip } from "../../components/common/InfoTip";
import { QualityBadge } from "../../components/common/QualityBadge";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import { useCurrency } from "../lib/currency";
import { chartSwatches } from "../../lib/overview";
import { ShareBar } from "./drawings";
import { CardsOrTable, Fact, Figure, FigureCard } from "./FigureCard";
import { groupTitleId, RUPEES, totalsFor, type Group, type Row, type Totals, type Xirr } from "./holdingFigures";
import { OneMark } from "./OneMark";
import { UpdatedOn } from "./UpdatedOn";

type HoldingsSummary = components["schemas"]["HoldingsSummaryResponse"];
type GroupRows = { group: Group; rows: Row[] };

export const moneyIn = (totals: Totals, privacy: boolean) => ({
  currency: totals.currency,
  decimals: totals.currency === "INR" ? 0 : 2,
  privacy,
});

const Rate: React.FC<{ xirr: Xirr | null; inColumn?: boolean }> = ({ xirr, inColumn }) =>
  xirr ? (
    <ReturnBadge kind="XIRR" ratePct={xirr.pct} annualised={xirr.annualised} compact inColumn={inColumn} />
  ) : (
    <>—</>
  );

/** What everything in view is worth, cost and earned. */
export const HoldingsHeadline: React.FC<{
  totals: Totals;
  count: number;
  /** Null until the server answers, or when it couldn't. */
  xirr: Xirr | null;
  xirrFailed: boolean;
  summary: HoldingsSummary | null;
  balanceOnly: boolean;
  rate: React.ReactNode;
  privacy: boolean;
}> = ({ totals, count, xirr, xirrFailed, summary, balanceOnly, rate, privacy }) => {
  const money = moneyIn(totals, privacy);
  const balances = balanceOnly && {
    label: "Fixed deposits with only a bank balance",
    note: "Invested and gain leave them out.",
  };
  return (
    // By its own width, not the window's: the details panel beside it takes some.
    <section aria-label="Totals" className="@container">
      <div className="grid grid-cols-2 gap-3 @min-[60rem]:grid-cols-[minmax(0,1.6fr)_repeat(3,minmax(0,1fr))]">
        <div className="col-span-2 @min-[60rem]:contents">
          <FigureCard
            strong
            label="Value"
            title={`Value · ${count} ${count === 1 ? "holding" : "holdings"}`}
            figure={
              <div className="py-2 font-serif-display text-3xl font-semibold leading-none tracking-tight 2xl:text-4xl">
                <Money value={totals.netWorth} {...money} />
              </div>
            }
          >
            <QualityBadge quality={summary?.market_value_quality} subject="Value" compact />
            {rate}
          </FigureCard>
        </div>
        <FigureCard label="Gain, not sold yet">
          <Figure>
            <Money value={totals.gain} pct={totals.gainPct} signed showArrow wrapPct {...money} />
          </Figure>
          <OneMark subject="Gain" figures={[{ of: "gain", quality: summary?.gain_quality }]} notes={[balances]} privacy={privacy} />
        </FigureCard>
        <FigureCard label="Invested">
          <Figure>
            <Money value={totals.invested} {...money} />
          </Figure>
          <OneMark subject="Invested" figures={[{ of: "invested", quality: summary?.invested_quality }]} notes={[balances]} privacy={privacy} />
        </FigureCard>
        <div className="col-span-2 @min-[60rem]:contents">
          <FigureCard label="XIRR" tip={<InfoTip term="XIRR" />}>
            {xirr || xirrFailed ? (
              <Figure>
                <Rate xirr={xirr} />
              </Figure>
            ) : (
              <p role="status" className="text-sm text-ink-muted">
                Loading…
              </p>
            )}
            {xirr?.multi_root_warning && (
              <p className="text-sm text-warning">
                These cashflows allow more than one answer, so don&apos;t rely on it
              </p>
            )}
            <p className="text-sm text-ink-muted">
              Counts sold holdings too
              {xirr && xirr.left_out_count > 0 &&
                ` · ${xirr.left_out_count} ${xirr.left_out_count === 1 ? "holding" : "holdings"} left out`}
            </p>
          </FigureCard>
        </div>
      </div>
    </section>
  );
};

/** Goes to the group's own table, and puts the keyboard there. */
export function openGroup(groupId: string) {
  const title = document.getElementById(groupTitleId(groupId));
  title?.scrollIntoView?.({ block: "start" });
  title?.focus({ preventScroll: true });
}

const GroupName: React.FC<{ group: Group; at: number; onOpen: (groupId: string) => void }> = ({ group, at, onOpen }) => (
  <span className="flex min-w-0 items-center gap-2">
    <span aria-hidden className={`size-2 shrink-0 rounded-full ${chartSwatches[at % chartSwatches.length]}`} />
    <Button
      variant="link"
      size="sm"
      className="h-auto! min-h-7 min-w-0 shrink! whitespace-normal! text-left"
      aria-label={`${group.label}: go to its holdings`}
      onClick={() => onOpen(group.id)}
    >
      <span className="whitespace-normal">{group.label}</span>
    </Button>
  </span>
);

const Gain: React.FC<{ totals: Totals; privacy: boolean; inColumn?: boolean }> = ({
  totals,
  privacy,
  inColumn = false,
}) => (
  <Money
    value={totals.gain}
    pct={totals.gainPct}
    signed
    showArrow
    inColumn={inColumn}
    wrapPct={!inColumn}
    {...moneyIn(totals, privacy)}
  />
);

/** Why the gain on cash and its XIRR can point two ways. */
const OnSpentDollars: React.FC<{ group: Pick<Group, "spent_dollars_gain">; privacy: boolean }> = ({ group, privacy }) =>
  Number(group.spent_dollars_gain ?? 0) !== 0 && (
    <p className="text-xs whitespace-normal text-ink-muted">
      XIRR also has <Money value={group.spent_dollars_gain} signed decimals={0} privacy={privacy} /> on dollars already spent
    </p>
  );

/** The plain part of a type's card: its gain, return, how many holdings and how old the data is. */
export const TypeFigures: React.FC<{
  totals: Totals;
  xirr: Xirr | null;
  count: number;
  /** Its key in the `groups` of `/api/data-age`. */
  ageId: string;
  subject: string;
  privacy: boolean;
}> = ({ totals, xirr, count, ageId, subject, privacy }) => (
  <>
    <dl className="flex flex-wrap justify-between gap-x-4 gap-y-1 pt-1 text-sm">
      <Fact name="Gain">
        <Gain totals={totals} privacy={privacy} />
      </Fact>
      <Fact name="XIRR">
        <Rate xirr={xirr} />
      </Fact>
    </dl>
    <p className="text-xs text-ink-muted">
      {count} {count === 1 ? "holding" : "holdings"}
      {xirr && xirr.left_out_count > 0 && `, ${xirr.left_out_count} not in XIRR`}
    </p>
    <UpdatedOn of="groups" id={ageId} subject={subject} />
    {xirr?.multi_root_warning && (
      <p className="text-xs text-warning">More than one XIRR fits, so don&apos;t rely on it</p>
    )}
  </>
);

/** A card for each asset type, in the order of the tables below. */
export const GroupCards: React.FC<{
  groups: GroupRows[];
  totalValue: number | null;
  privacy: boolean;
  /** Goes to a type's holdings; when left out they are on this page. */
  onOpen?: (groupId: string) => void;
}> = ({ groups, totalValue, privacy, onOpen = openGroup }) => {
  const view = useCurrency();
  const all = groups.map(({ group, rows }) => {
    const holdings = rows.map((r) => r.holding);
    const rupees = totalsFor(holdings, RUPEES, group.totals).netWorth;
    return {
      group,
      count: rows.length,
      totals: totalsFor(holdings, view, group.totals),
      share: rupees !== null && totalValue ? (rupees / totalValue) * 100 : null,
    };
  });
  const shareText = (share: number | null) => (share === null ? "—" : `${share.toFixed(1)}%`);
  return (
    <CardsOrTable
      title="By investment type"
      table={
        <Card className="overflow-x-auto" tabIndex={0} role="region" aria-label="By investment type table">
          <table className="cv-ledger-table" aria-label="By investment type">
            <thead>
              <tr>
                <th>Type</th>
                <th className="num">Value</th>
                <th className="num">Share</th>
                <th className="num">Gain, not sold yet</th>
                <th className="num">XIRR</th>
              </tr>
            </thead>
            <tbody>
              {all.map(({ group, totals, share }, i) => (
                <tr key={group.id}>
                  <td>
                    <GroupName group={group} at={i} onOpen={onOpen} />
                    <UpdatedOn of="groups" id={group.id} subject={group.label} />
                  </td>
                  <td className="num font-semibold">
                    <Money value={totals.netWorth} {...moneyIn(totals, privacy)} />
                  </td>
                  <td className="num">{shareText(share)}</td>
                  <td className="num">
                    <Gain totals={totals} privacy={privacy} inColumn />
                    <OnSpentDollars group={group} privacy={privacy} />
                  </td>
                  <td className="num">
                    <Rate xirr={group.xirr} inColumn />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      }
    >
      <ul className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
        {all.map(({ group, count, totals, share }, i) => (
          <li key={group.id} className="min-w-0">
            <FigureCard
              label={group.label}
              className="h-full"
              title={<GroupName group={group} at={i} onOpen={onOpen} />}
              figure={
                <div className="flex flex-wrap items-baseline justify-between gap-x-2 text-lg font-semibold">
                  <Money value={totals.netWorth} {...moneyIn(totals, privacy)} />
                  <span className="text-base tabular-nums text-ink-muted">{shareText(share)}</span>
                </div>
              }
            >
              {share !== null && <ShareBar pct={share} className={chartSwatches[i % chartSwatches.length]} />}
              <TypeFigures
                totals={totals}
                xirr={group.xirr}
                count={count}
                ageId={group.id}
                subject={group.label}
                privacy={privacy}
              />
              <OnSpentDollars group={group} privacy={privacy} />
            </FigureCard>
          </li>
        ))}
      </ul>
    </CardsOrTable>
  );
};
