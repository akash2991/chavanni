import React, { useState } from "react";
import type { components } from "../../api/schema";
import { InfoTip } from "../../components/common/InfoTip";
import { Money } from "../../components/money/Money";
import { Badge, Button, Callout, Card, SegmentedControl } from "../../components/ui";
import { type ScopedReport, useLoaded } from "../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { maskPanText } from "../../lib/pan";
import { FamilyRent } from "./FamilyRent";
import { Fact } from "./FigureCard";
import { TaxChart } from "./TaxChart";
import { ListBadge, Outcome, regimeName, TaxReturnYear } from "./TaxReturnYear";

type TaxReturnsResponse = components["schemas"]["TaxReturnsResponse"];
type Owner = components["schemas"]["TaxReturnOwnerDto"];
type Row = components["schemas"]["TaxReturnRowDto"];

type By = "person" | "year";
const BY_KEY = "chavanni_tax_group_by";

function savedBy(): By {
  try {
    return localStorage.getItem(BY_KEY) === "year" ? "year" : "person";
  } catch {
    return "person";
  }
}

export interface TaxReturnList {
  loaded: ScopedReport<TaxReturnsResponse>;
  by: By;
  setBy: (by: By) => void;
  owners: Owner[];
  /** Financial years with a paper of these people. */
  years: string[];
}

/** The tax papers of one person by `pan_id`, or of the family (""), with its HUFs without a PAN here. */
export function useTaxReturns(panId: string, shown: boolean): TaxReturnList {
  const loaded = useLoaded<TaxReturnsResponse>(shown ? "/api/tax-returns" : null, null);
  const owners = (loaded.data?.owners ?? []).filter((o) => !panId || o.pan_id === panId);
  const [by, choose] = useState(savedBy);
  const setBy = (next: By) => {
    choose(next);
    try {
      localStorage.setItem(BY_KEY, next);
    } catch {
      // Storage is full or blocked: the choice lasts until the page closes.
    }
  };
  return { loaded, owners, by, setBy, years: owners.flatMap((o) => o.years.map((y) => y.financial_year)) };
}

/** One table for each person or for each year. Not shown when one person or one year is all there is. */
export const GroupReturns: React.FC<{ returns: TaxReturnList; year: string }> = ({ returns, year }) =>
  year || returns.owners.length < 2 || new Set(returns.years).size < 2 ? null : (
    <SegmentedControl
      label="Group by"
      size="sm"
      value={returns.by}
      onValueChange={returns.setBy}
      items={[{ value: "person", label: "Person" }, { value: "year", label: "Year" }]}
    />
  );

const AT_FILING = { refund: "refund", paid: "extra tax paid", to_pay: "to pay" };

/** What filing the return settled: a refund, extra tax, or nothing. */
const AtFiling: React.FC<{ row: Row; privacy: boolean }> = ({ row, privacy }) => {
  const { outcome, amount, reason } = row.at_filing;
  if (outcome === "nothing") return <span className="text-ink-muted">Nothing due</span>;
  if (outcome === "not_known") return <Unknown why={reason} />;
  return (
    <>
      <span className="font-semibold"><Outcome of={outcome}><Money value={amount} privacy={privacy} keepCurrency /></Outcome></span>{" "}
      <span className="block text-xs whitespace-normal">{AT_FILING[outcome]}</span>
    </>
  );
};

const Unknown: React.FC<{ why: string | null }> = ({ why }) => (
  <>
    — <span className="block text-xs whitespace-normal text-ink-muted">{why}</span>
  </>
);

/** Everything earned, which only a computation has. */
const TotalIncome: React.FC<{ row: Row; privacy: boolean }> = ({ row, privacy }) =>
  row.total_income === null ? (
    <Unknown why={row.total_income_note} />
  ) : (
    <Money value={row.total_income} privacy={privacy} keepCurrency />
  );

/** The badge beside it already says that the computation differs. */
const regimeNote = (row: Row) => (row.status === "differs" && row.regime ? null : row.regime_note);

/** When and how the return was filed. */
const filedText = (row: Row) =>
  [row.filed_on && formatDayMonth(row.filed_on), row.form, row.revised && "Revised"].filter(Boolean).join(" · ");

const Documents: React.FC<{ row: Row }> = ({ row }) => (
  <>
    <div className="text-ink-muted">{row.missing.length > 0 ? `Missing: ${row.missing.join(", ")}` : "All documents here"}</div>
    {row.lower_lines > 0 && (
      <div className="text-warning">
        {row.lower_lines === 1 ? "1 income line is" : `${row.lower_lines} income lines are`} lower in the return
      </div>
    )}
    {row.not_adding_up > 0 && (
      <div className="text-warning">
        {row.not_adding_up === 1 ? "1 document doesn't" : `${row.not_adding_up} documents don't`} add up
      </div>
    )}
  </>
);

/** One person's year. `name` is what tells it from the others in its table: the year, or the person. */
interface Line {
  row: Row;
  label: string;
  name: string;
  noPan: boolean;
}

const NoPan = () => <Badge tone="warning">PAN not in Chavanni</Badge>;

const OpenYear: React.FC<{ line: Line; onOpen: (id: number) => void }> = ({ line: { row, label, name }, onOpen }) => (
  <Button
    variant="link"
    size="sm"
    className="h-auto! min-h-7 whitespace-normal! text-left"
    aria-label={`Open FY ${row.financial_year} of ${label}`}
    onClick={() => onOpen(row.id)}
  >
    {/* Some themes keep plain button text on one line. */}
    <span className="whitespace-normal">{name}</span>
  </Button>
);

/** One year on a phone, where the table's columns don't fit. */
const YearCard: React.FC<{ line: Line; privacy: boolean; onOpen: (id: number) => void }> = ({
  line, privacy, onOpen,
}) => {
  const { row } = line;
  const note = regimeNote(row);
  return (
    <li className="space-y-1.5 border-t border-rule px-3 py-2.5 text-sm first:border-t-0">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <OpenYear line={line} onOpen={onOpen} />
        {line.noPan && <NoPan />}
        <ListBadge row={row} />
      </div>
      <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5">
        <Fact name="Total income"><TotalIncome row={row} privacy={privacy} /></Fact>
        <Fact name="Taxable income"><Money value={row.taxable_income} privacy={privacy} keepCurrency /></Fact>
        <Fact name="Tax"><Money value={row.tax} privacy={privacy} keepCurrency /></Fact>
        <Fact name="At filing"><AtFiling row={row} privacy={privacy} /></Fact>
      </dl>
      <p>
        Regime: <strong>{regimeName(row)}</strong>
        {note && <span className="text-ink-muted"> · {note}</span>}
      </p>
      <div className="text-xs text-ink-muted">{filedText(row)}</div>
      <Documents row={row} />
    </li>
  );
};

/** Fixed widths, so that every table has its columns at the same places. The first is the year or the person. */
const COLUMNS = [
  ["Return", "w-[19%]"], ["Regime", "w-[11%]"], ["Total income", "num w-[11%]"], ["Taxable income", "num w-[12%]"],
  ["Tax", "num w-[10%]"], ["At filing", "num w-[12%]"], ["Documents", "w-[15%]"],
] as const;

const ReturnsTable: React.FC<{
  title: string;
  /** What a line is: a year of this person, or a person in this year. */
  each: "Year" | "Person";
  noPan?: boolean;
  lines: Line[];
  privacy: boolean;
  onOpen: (id: number) => void;
}> = ({ title, each, noPan = false, lines, privacy, onOpen }) => {
  const name = each === "Year" ? `Tax returns of ${title}` : `Tax returns for ${title}`;
  return (
    <Card as="section">
      <div className="flex flex-wrap items-center gap-2 border-b border-rule px-3 py-2">
        <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
        {noPan && <NoPan />}
      </div>
      <ul className="md:hidden" aria-label={`${name}, by ${each.toLowerCase()}`}>
        {lines.map((line) => (
          <YearCard key={line.row.id} line={line} privacy={privacy} onOpen={onOpen} />
        ))}
      </ul>
      <div className="hidden overflow-x-auto md:block" tabIndex={0} role="region" aria-label={`${name}, table`}>
        <table className="cv-ledger-table min-w-[1120px] table-fixed" aria-label={name}>
          <thead>
            <tr>
              <th className="cv-sticky-col w-[10%]">{each}</th>
              {COLUMNS.map(([column, look]) => (
                <th key={column} className={look}>
                  {column}
                  {column === "Total income" && (
                    <InfoTip label="Total income" explanation="Everything earned, before exemptions and deductions" />
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => {
              const { row } = line;
              const note = regimeNote(row);
              return (
                <tr key={row.id}>
                  <td className="cv-sticky-col">
                    <OpenYear line={line} onOpen={onOpen} />
                    {line.noPan && <div className="text-xs whitespace-normal text-warning">PAN not in Chavanni</div>}
                  </td>
                  <td>
                    <ListBadge row={row} />
                    <div className="text-xs text-ink-muted">{filedText(row) || "—"}</div>
                  </td>
                  <td>
                    {regimeName(row)}
                    {note && <div className="text-xs whitespace-normal text-ink-muted">{note}</div>}
                  </td>
                  <td className="num"><TotalIncome row={row} privacy={privacy} /></td>
                  <td className="num"><Money value={row.taxable_income} privacy={privacy} keepCurrency /></td>
                  <td className="num"><Money value={row.tax} privacy={privacy} keepCurrency /></td>
                  <td className="num"><AtFiling row={row} privacy={privacy} /></td>
                  <td className="text-sm whitespace-normal"><Documents row={row} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
};

/** What was filed for each person and year, from the tax papers imported, and what is missing. */
export const TaxReturns: React.FC<{
  returns: TaxReturnList;
  /** `pan_id` of one person; "" for the family. */
  panId: string;
  /** One financial year; "" for all. */
  year: string;
  privacy: boolean;
}> = ({ returns: { loaded, owners, years, by: chosen }, panId, year, privacy }) => {
  const { data, failed, retry } = loaded;
  // One year is one table, and so is one person.
  const by = year ? "year" : owners.length < 2 ? "person" : chosen;
  const view = `${year} ${by}`;
  // A return that was opened closes when another year, person or grouping is chosen above.
  const [opened, setOpened] = useState<{ id: number; view: string } | null>(null);
  const open = opened?.view === view && owners.some((o) => o.years.some((y) => y.id === opened.id)) ? opened.id : null;
  const onOpen = (id: number) => setOpened({ id, view });
  const lines = owners.flatMap((o) =>
    o.years.map((row) => ({ row, label: maskPanText(o.label), noPan: o.pan_id === null }))
  );
  const shownYears = [...new Set(years)].filter((y) => !year || y === year).sort().reverse();

  return (
    <div className="space-y-3">
      {failed && (
        <Callout
          tone="error"
          title="Tax returns couldn't be loaded"
          action={
            <Button size="sm" onClick={retry}>
              Try again
            </Button>
          }
        >
          {failed}
        </Callout>
      )}
      {!failed && !data && <p className="text-ink-muted">Loading tax returns…</p>}
      {data && owners.length === 0 && (
        <Callout title="No tax documents here yet">
          Import a folder of PDFs with <code>chavanni tax-documents import FOLDER</code>. It reads Form
          26AS, AIS, TIS, ITR acknowledgments and tax computations.
        </Callout>
      )}
      {open !== null ? (
        <>
          <Button size="sm" variant="ghost" onClick={() => setOpened(null)}>
            Back to all returns
          </Button>
          <TaxReturnYear key={open} id={open} privacy={privacy} />
        </>
      ) : (
        <>
          {data && <FamilyRent key={panId} owner={panId} year={year} privacy={privacy} />}
          {!year && <TaxChart owners={owners} privacy={privacy} />}
          {owners.length > 0 && shownYears.length === 0 && (
            <p className="text-ink-muted">No tax papers here for FY {year}.</p>
          )}
          {by === "year"
            ? shownYears.map((y) => (
                <ReturnsTable
                  key={y}
                  title={`FY ${y}`}
                  each="Person"
                  lines={lines.filter((l) => l.row.financial_year === y).map((l) => ({ ...l, name: l.label }))}
                  privacy={privacy}
                  onOpen={onOpen}
                />
              ))
            : owners.map((o) => (
                <ReturnsTable
                  key={o.pan_id ?? o.label}
                  title={maskPanText(o.label)}
                  each="Year"
                  noPan={o.pan_id === null}
                  lines={o.years.map((row) => ({
                    row, label: maskPanText(o.label), name: `FY ${row.financial_year}`, noPan: false,
                  }))}
                  privacy={privacy}
                  onOpen={onOpen}
                />
              ))}
        </>
      )}
      <p className="text-sm text-ink-muted">
        This compares documents. It isn&apos;t tax advice: ask your CA about any difference.
      </p>
    </div>
  );
};
