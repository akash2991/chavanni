import React, { useId, useState } from "react";
import type { components } from "../../api/schema";
import { QualityBadge } from "../../components/common/QualityBadge";
import { Money } from "../../components/money/Money";
import { Badge, Button, Card, IconButton } from "../../components/ui";
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight } from "../../components/ui/icons";
import { useCurrency } from "../lib/currency";
import { PMS_CONTENTS } from "../lib/assetTypes";
import { holdingName } from "../lib/holdingName";
import { formatDayMonth } from "../../lib/istDate";
import { instrumentKindLabel } from "../../lib/labels";
import { screenText } from "../../lib/privacy";
import { hasQualityBadge } from "../../lib/quality";
import { unmatchedBadgeLabel, unmatchedUnitVerb } from "../../lib/unmatched";
import {
  COLUMN_NAMES,
  cell,
  columnHeading,
  columnsOf,
  hasNavs,
  insideColumns,
  OtherRate,
  tableColumns,
  type CellContext,
  type ColumnId,
} from "./holdingColumns";
import { Dot } from "./stockMoney/StockView";
import { groupTitleId, RUPEES, shortNames, sumKnown, totalsFor, type Group, type Row, type ServerTotals } from "./holdingFigures";

import { OtherDay, UpdatedOn, useUsualDay } from "./UpdatedOn";

type UnmatchedSale = components["schemas"]["UnmatchedSaleDto"];

export interface Sort {
  id: ColumnId;
  desc: boolean;
}

interface HoldingGroupProps {
  group: Group;
  /** Already searched, filtered and sorted. */
  rows: Row[];
  /** The fund type or fund house these rows are limited to. */
  only?: { label: string; totals?: ServerTotals } | null;
  /** Under the heading, above the rows. */
  choice?: React.ReactNode;
  totalValue: number | null;
  /** The rate named at the top of the page. */
  pageRate: string | null;
  /** False when one person is chosen: there is nobody to split by. */
  family: boolean;
  privacy: boolean;
  sort: Sort;
  onSort: (id: ColumnId) => void;
  openIds: ReadonlySet<number>;
  onToggle: (instrumentId: number) => void;
  selectedInstrumentId: number | null;
  onSelectInstrument: (id: number) => void;
  accountName: (sale: UnmatchedSale) => string;
  /** Each holding's colour in the chart above, if there is one. */
  colours?: ReadonlyMap<number, string>;
}

const code = ({ holding: h }: Row, privacy: boolean): string =>
  h.isin ||
  (h.ticker !== holdingName(h) && h.ticker) ||
  (h.us_wallet
    ? "At a US broker"
    : [instrumentKindLabel(h.kind), !privacy && h.fd_reference_masked].filter(Boolean).join(" · "));

/** The one person who holds all of it, or null: then `Holders` names them. */
const onlyHolder = (row: Row): string | null => {
  const names = shortNames(row.people.map((p) => p.label));
  return names.length === 1 && Object.keys(row.gaps).length === 0 ? names[0] : null;
};

/** Name, badges and the notes that say what is wrong or still due. */
const Title: React.FC<
  { row: Row; named?: boolean } & Pick<HoldingGroupProps, "privacy" | "accountName" | "pageRate" | "family">
> = ({
  row,
  named = true,
  privacy,
  accountName,
  pageRate,
  family,
}) => {
  const owner = family ? onlyHolder(row) : null;
  const view = useCurrency();
  const h = row.holding;
  const sales = h.unmatched_sales ?? [];
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-1.5 font-semibold text-ink">
        {named && <span className="break-words">{holdingName(h)}</span>}
        {h.nps_details?.locked && <Badge>Locked</Badge>}
        {h.plan_type === "regular" && <Badge tone="warning">Regular</Badge>}
        <QualityBadge quality={h.quality} subject={holdingName(h)} compact />
      </div>
      {h.full_name && <div className="text-xs text-ink-muted">{h.full_name}</div>}
      <div className="text-xs text-ink-muted">
        <span className="font-mono-code">{code(row, privacy)}</span>
        {(row.fundType?.label ?? h.sub_category) ? ` · ${row.fundType?.label ?? h.sub_category}` : ""}
        {owner && ` · ${owner}`}
        {row.manager && ` · Managed by ${row.manager}`}
      </div>
      <UpdatedOn of="holdings" id={h.instrument_id} subject={holdingName(h)} />
      {sales.length > 0 && (
        <details className="text-xs text-warning" onClick={(e) => e.stopPropagation()}>
          <summary className="cursor-pointer">{unmatchedBadgeLabel(sales)}</summary>
          {sales.map((s) => (
            <p key={s.event_id}>
              {s.units} units {unmatchedUnitVerb([s])} on {s.sell_date} ({accountName(s)}): {s.cause}
            </p>
          ))}
        </details>
      )}
      {h.pending_bonus_note && (
        <div className="text-xs text-warning">{screenText(h.pending_bonus_note, privacy)}</div>
      )}
      {h.fx_missing_date && (
        <div className="text-xs text-warning">
          No exchange rate for {formatDayMonth(h.fx_missing_date)}, so there is no rupee value
        </div>
      )}
      <OtherRate row={row} pageRate={pageRate} inRupees={view.choice === "INR"} />
    </>
  );
};

/** Whether each person's line says more than the row does. */
const inParts = (row: Row) => row.people.length > 1 || (row.people.length > 0 && Object.keys(row.gaps).length > 0);

/** A closed row: its name, what it is and who holds it, and in a word what is wrong with it. */
const ShortTitle: React.FC<{ row: Row; open: boolean; privacy: boolean; family: boolean; pricesDay: string | null; usualDay: string | null; colour: string | undefined }> = ({
  row, open, privacy, family, pricesDay, usualDay, colour,
}) => {
  const h = row.holding;
  const names = family ? shortNames(row.people.map((p) => p.label)) : [];
  const what = h.full_name ?? ((h.ticker !== holdingName(h) && h.ticker) || row.fundType?.label || (row.deposit && code(row, privacy)) || h.sub_category);
  const who = names.length > 1 ? `${names.length} people` : names[0];
  // An open row says it in full.
  const note = open ? null : shortNote(row, false);
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center gap-x-1.5 font-semibold text-ink">
        <span className="break-words"><Dot colour={colour} />{holdingName(h)}</span>
        {h.nps_details?.locked && <Badge>Locked</Badge>}
        {h.plan_type === "regular" && <Badge tone="warning">Regular</Badge>}
        <QualityBadge quality={h.quality} subject={holdingName(h)} compact />
      </div>
      <div className="text-xs text-ink-muted">
        {[what, who].filter(Boolean).join(" · ")}
        {h.price_date && pricesDay && h.price_date < pricesDay && ` · Price of ${formatDayMonth(h.price_date)}`}
        <OtherDay id={h.instrument_id} usual={usualDay} />
        {note && <span className="text-warning"> · {note}</span>}
      </div>
    </div>
  );
};

/** The people who hold it, opening to each one's line. */
const Holders: React.FC<{ row: Row; open: boolean; onToggle: () => void }> = ({ row, open, onToggle }) => {
  const names = shortNames(row.people.map((p) => p.label));
  if (names.length <= 1 && Object.keys(row.gaps).length === 0) return null;
  const count = names.length === 1 ? "1 person" : `${names.length} people`;
  return (
    <Button
      variant="ghost"
      size="sm"
      className="-ml-2 h-auto! min-h-7 max-w-full whitespace-normal! text-left"
      aria-expanded={open}
      // Starts with the words on the button, so voice control finds it by them.
      aria-label={`${[count, names.join(", ")].filter(Boolean).join(": ")}, each person's part of ${holdingName(row.holding)}`}
      icon={open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
      onClick={(e) => {
        e.stopPropagation();
        onToggle();
      }}
    >
      {names.length > 0 && names.length <= 3 ? `${count}: ${names.join(", ")}` : count}
    </Button>
  );
};

const GapNote: React.FC<{ row: Row; privacy: boolean }> = ({ row, privacy }) => {
  const native = row.gaps.native_market_value;
  const value = native ?? row.gaps.market_value;
  return (
    <span className="text-sm text-warning">
      These lines don&apos;t add up to the holding.{" "}
      {value !== undefined && (
        <>
          <Money
            value={value}
            currency={native !== undefined ? row.holding.currency : "INR"}
            privacy={privacy}
            decimals={2}
          />{" "}
          of its value is in nobody&apos;s line.{" "}
        </>
      )}
      An account may have no owner: check Settings.
    </span>
  );
};

/** What a closed row on a phone must still warn about. The rest of the note opens with the row. */
function shortNote({ holding: h, gaps }: Row, withQuality = true): string | null {
  const notes = [
    (h.unmatched_sales?.length ?? 0) > 0 && unmatchedBadgeLabel(h.unmatched_sales!),
    h.fx_missing_date && "No exchange rate",
    Object.keys(gaps).length > 0 && "Lines don't add up",
    h.pending_bonus_note && "Bonus to check",
    withQuality && hasQualityBadge(h.quality) && h.quality!.label,
  ].filter(Boolean);
  return notes.length > 0 ? notes.join(" · ") : null;
}

/** What a group's subtotal leaves out, in words. */
function leftOut(rows: Row[], groupId: string, costUnknown: number, unpriced: number): string | null {
  if (groupId === "fixed_deposits") {
    const n = rows.filter((r) => !r.deposit?.principal).length;
    return n > 0 ? `The subtotal leaves out the principal of ${n} ${n === 1 ? "deposit" : "deposits"}: it isn't known.` : null;
  }
  const parts = [
    groupId !== "cash" && costUnknown > 0 && `invested and gain leave out ${costUnknown} without a known cost`,
    unpriced > 0 && `all amounts leave out ${unpriced} without a value`,
  ].filter(Boolean);
  if (parts.length === 0) return null;
  const text = parts.join("; ");
  return `In the subtotal, ${text}.`;
}

/** A phone's holding: its name, value and gain on one line, opening to everything the table has. */
const PhoneHolding: React.FC<
  Omit<HoldingGroupProps, "rows"> & { row: Row; children: (linesOpen: boolean) => React.ReactNode }
> = ({ row, children, ...props }) => {
  const { privacy, group, onSelectInstrument } = props;
  const [shown, setShown] = useState(false);
  const partsId = useId();
  const h = row.holding;
  const id = h.instrument_id;
  const linesOpen = props.openIds.has(id);
  const names = props.family ? shortNames(row.people.map((p) => p.label)) : [];
  const note = shortNote(row);
  const figure = (column: ColumnId) =>
    cell(column, { row, group, totalValue: props.totalValue, exact: false, inColumn: false, privacy });
  return (
    <article
      aria-label={holdingName(h)}
      data-selected={props.selectedInstrumentId === id ? "true" : undefined}
      className={props.selectedInstrumentId === id ? "bg-surface-sunken" : ""}
    >
      <button
        type="button"
        aria-expanded={shown}
        aria-controls={shown ? partsId : undefined}
        className="flex min-h-11 w-full cursor-pointer items-start gap-2 px-3 py-2 text-left"
        onClick={() => setShown(!shown)}
      >
        <span className="min-w-0 flex-1">
          <span className="line-clamp-2 text-sm font-semibold break-words text-ink">{holdingName(h)}</span>
          {!shown && names.length > 0 && (
            <span className="block text-xs text-ink-muted">
              {names.length > 2 ? `${names.length} people` : names.join(", ")}
            </span>
          )}
          {!shown && note && <span className="block text-xs text-warning">{note}</span>}
        </span>
        <span className="shrink-0 text-right text-sm tabular-nums">
          <span className="block">{figure("value")}</span>
          {columnsOf(group.id).includes("gain") && <span className="block text-xs">{figure("gain")}</span>}
        </span>
        {shown ? (
          <ChevronDown aria-hidden className="mt-0.5 size-4 shrink-0 text-ink-muted" />
        ) : (
          <ChevronRight aria-hidden className="mt-0.5 size-4 shrink-0 text-ink-muted" />
        )}
      </button>
      {shown && (
        <div id={partsId} className="space-y-2 px-3 pb-3">
          <Title {...props} row={row} named={false} />
          {children(linesOpen)}
          {linesOpen && Object.keys(row.gaps).length > 0 && <GapNote row={row} privacy={privacy} />}
          <div className="flex flex-wrap items-center justify-between gap-x-2">
            {props.family ? <Holders row={row} open={linesOpen} onToggle={() => props.onToggle(id)} /> : <span />}
            <Button
              variant="link"
              size="sm"
              aria-label={`View details for ${holdingName(h)}`}
              onClick={() => onSelectInstrument(id)}
            >
              Details
            </Button>
          </div>
        </div>
      )}
    </article>
  );
};

/** One asset type: a table on a wide screen, cards on a phone, and its subtotal. */
export const HoldingGroup: React.FC<HoldingGroupProps> = (props) => {
  const { group, rows, only, choice, totalValue, privacy, sort, onSort, openIds, onToggle, onSelectInstrument } = props;
  const subtotalName = only ? `Subtotal: ${only.label}` : "Subtotal";
  const view = useCurrency();
  const columns = columnsOf(group.id);
  const across = tableColumns(group.id);
  const inside = insideColumns(group.id);
  const usual = useUsualDay(rows.map((r) => r.holding.instrument_id));
  const held = rows.map((r) => r.holding);
  const whole = rows.length === group.totals?.count;
  // One fund type on its own has its own total.
  const added = only?.totals ?? group.totals;
  const totals = totalsFor(held, view, added);
  const inRupees = totalsFor(held, RUPEES, added);
  const own = { currency: totals.currency, decimals: totals.currency === "INR" ? 0 : 2, privacy };
  const note = leftOut(rows, group.id, totals.costUnknownCount, totals.unpricedCount);

  const subtotal = (id: ColumnId, inColumn: boolean): React.ReactNode => {
    switch (id) {
      case "weight":
        return inRupees.netWorth !== null && totalValue
          ? `${((inRupees.netWorth / totalValue) * 100).toFixed(1)}%`
          : "—";
      case "invested":
        return <Money value={totals.invested} {...own} />;
      case "value":
        return <Money value={totals.netWorth} {...own} />;
      case "gain":
        return <Money value={totals.gain} pct={totals.gainPct} signed showArrow inColumn={inColumn} {...own} />;
      case "principal":
        return <Money value={whole ? group.principal : sumKnown(rows.map((r) => r.deposit?.principal))} privacy={privacy} />;
      case "interest":
        return <Money value={whole ? group.interest : sumKnown(rows.map((r) => r.deposit?.interest))} privacy={privacy} />;
      default:
        return null;
    }
  };

  const context = (row: Row, open: boolean, inColumn: boolean): CellContext => ({
    row,
    group,
    totalValue,
    exact: open,
    inColumn,
    privacy,
  });
  const lines = (row: Row) =>
    row.people.map((p) => ({
      person: p,
      part: { amounts: p, units: p.units, deposit: p.deposit },
      name: (
        <>
          {p.label}
          {p.share_pct !== null && <span className="text-ink-muted"> · {p.share_pct}% of this</span>}
        </>
      ),
    }));

  return (
    <section aria-label={group.label} className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 id={groupTitleId(group.id)} tabIndex={-1} className="text-lg font-semibold tracking-tight">
          {group.label}
          {only && `: ${only.label}`} <span className="text-sm font-normal text-ink-muted">({rows.length})</span>
        </h2>
        <span className="text-sm text-ink-muted">
          {[
            group.prices_as_of && group.id !== "pms" && `${hasNavs(group.id) ? "NAVs" : "Prices"} of ${formatDayMonth(group.prices_as_of)}`,
            usual && `Updated ${formatDayMonth(usual.day)}`,
          ].filter(Boolean).join(" · ")}{" "}
          {usual?.old && <Badge>Old</Badge>}
        </span>
      </div>

      {choice}
      {rows.length === 0 && <p className="text-base text-ink-muted">No {only?.label} funds match.</p>}

      <Card className={`hidden overflow-x-auto ${rows.length > 0 ? "md:block" : ""}`} tabIndex={0} role="region" aria-label={`${group.label} table`}>
        <table className="cv-ledger-table v2-holdings-table" aria-label={group.label}>
          <thead>
            <tr>
              {(["name", ...across] as ColumnId[]).map((id, i) => (
                <th
                  key={id}
                  onClick={() => onSort(id)}
                  aria-sort={sort.id === id ? (sort.desc ? "descending" : "ascending") : undefined}
                  className={`cursor-pointer select-none hover:text-ink ${i === 0 ? "cv-sticky-col" : "num"}`}
                >
                  <span className="inline-flex items-center gap-1">
                    {columnHeading(id, group.id)}
                    {sort.id === id &&
                      (sort.desc ? (
                        <ArrowDown className="size-3 text-accent" />
                      ) : (
                        <ArrowUp className="size-3 text-accent" />
                      ))}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const id = row.holding.instrument_id;
              const open = openIds.has(id);
              return (
                <React.Fragment key={id}>
                  <tr
                    tabIndex={0}
                    className="cursor-pointer"
                    data-selected={props.selectedInstrumentId === id ? "true" : undefined}
                    onClick={(e) => {
                      // A focused row is the place Esc returns to when its panel closes.
                      e.currentTarget.focus({ preventScroll: true });
                      onSelectInstrument(id);
                    }}
                    onKeyDown={(e) => {
                      if (e.target !== e.currentTarget || (e.key !== "Enter" && e.key !== " ")) return;
                      e.preventDefault();
                      onSelectInstrument(id);
                    }}
                  >
                    <td className="cv-sticky-col">
                      <div className="flex min-w-40 items-start gap-1">
                        <IconButton
                          size="sm"
                          label={`${holdingName(row.holding)}: ${props.family && inParts(row) ? "units, cost and each person's part" : "units, cost and dates"}`}
                          aria-expanded={open}
                          onClick={(e) => {
                            e.stopPropagation();
                            onToggle(id);
                          }}
                        >
                          {open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
                        </IconButton>
                        <ShortTitle row={row} open={open} privacy={privacy} family={props.family} pricesDay={group.prices_as_of} usualDay={usual?.day ?? null} colour={props.colours?.get(id)} />
                      </div>
                    </td>
                    {across.map((column) => (
                      <td key={column} className="num">
                        {cell(column, context(row, open, true))}
                      </td>
                    ))}
                  </tr>
                  {open && (
                    <tr>
                      <td colSpan={across.length + 1} className="bg-surface-sunken whitespace-normal!">
                        <div className="space-y-2 pl-8">
                          <Title row={row} {...props} named={false} />
                          {inside.length > 0 && (
                            <Fields wide columns={inside} group={group} render={(c) => cell(c, context(row, true, false))} />
                          )}
                        </div>
                      </td>
                    </tr>
                  )}
                  {open && inParts(row) &&
                    lines(row).map(({ person, part, name }) => (
                      <tr key={person.pan_id} data-testid="person-line">
                        <td className="cv-sticky-col">
                          <div className="pl-8 text-sm">
                            {name}
                            {inside.includes("units") && (
                              <div className="text-xs text-ink-muted">
                                {cell("units", context(row, true, false), part)} units, {cell("invested", context(row, true, false), part)} invested
                              </div>
                            )}
                          </div>
                        </td>
                        {across.map((column) => (
                          <td key={column} className="num text-sm">
                            {cell(column, context(row, true, true), part)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  {open && Object.keys(row.gaps).length > 0 && (
                    <tr>
                      <td colSpan={across.length + 1}>
                        <GapNote row={row} privacy={privacy} />
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              );
            })}
          </tbody>
          <tfoot>
            <tr>
              <td>{subtotalName}</td>
              {across.map((column) => (
                <td key={column} className="num">
                  {subtotal(column, true)}
                </td>
              ))}
            </tr>
          </tfoot>
        </table>
      </Card>

      <div className={rows.length > 0 ? "space-y-2 md:hidden" : "hidden"} data-testid="holding-cards">
        <Card className="divide-y divide-rule">
          {rows.map((row) => (
            <PhoneHolding key={row.holding.instrument_id} row={row} {...props}>
              {(open) => (
                <>
                  <Fields columns={columns} group={group} render={(c) => cell(c, context(row, open, false))} />
                  {open &&
                    lines(row).map(({ person, part, name }) => (
                      <div key={person.pan_id} className="space-y-1 border-t border-rule pt-2">
                        <div className="text-sm">{name}</div>
                        <Fields columns={columns} group={group} render={(c) => cell(c, context(row, true, false), part)} />
                      </div>
                    ))}
                </>
              )}
            </PhoneHolding>
          ))}
        </Card>
        <Card className="space-y-1 bg-surface-sunken p-3">
          <div className="text-sm font-semibold">{group.label}: {only && `${only.label}, `}subtotal</div>
          <Fields columns={columns} group={group} render={(c) => subtotal(c, false)} />
        </Card>
      </div>
      {note && <p className="text-sm text-ink-muted">{note}</p>}
      {group.id === "pms" && (
        <p className="text-sm text-ink-muted">
          {PMS_CONTENTS} Its value is the last one entered: open it to enter a new one.
        </p>
      )}
    </section>
  );
};

/** A phone card's figures, two to a line, leaving out columns that have nothing for it. */
const Fields: React.FC<{
  columns: ColumnId[];
  group: Group;
  render: (id: ColumnId) => React.ReactNode;
  /** All on one line, where there is room. */
  wide?: boolean;
}> = ({ columns, group, render, wide = false }) => (
  <dl className={`text-sm tabular-nums ${wide ? "flex flex-wrap gap-x-10 gap-y-1" : "grid grid-cols-2 gap-x-3 gap-y-1.5"}`}>
    {columns.map((id) => {
      const shown = render(id);
      if (shown === null) return null;
      return (
        <div key={id} className="min-w-0">
          <dt className="text-xs text-ink-muted">
            {id === "price" && hasNavs(group.id) ? "NAV" : COLUMN_NAMES[id]}
          </dt>
          <dd className="break-words">{shown}</dd>
        </div>
      );
    })}
  </dl>
);
