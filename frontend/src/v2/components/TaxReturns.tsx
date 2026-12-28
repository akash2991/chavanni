import React, { useState } from "react";
import type { components } from "../../api/schema";
import { Money } from "../../components/money/Money";
import { Badge, Button, Callout, Card } from "../../components/ui";
import { type ScopedReport, useLoaded } from "../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { maskPanText } from "../../lib/pan";
import { FamilyRent } from "./FamilyRent";
import { Fact } from "./FigureCard";
import { ListBadge, regimeName, TaxReturnYear } from "./TaxReturnYear";

type TaxReturnsResponse = components["schemas"]["TaxReturnsResponse"];
type Owner = components["schemas"]["TaxReturnOwnerDto"];
type Row = components["schemas"]["TaxReturnRowDto"];

export interface TaxReturnList {
  loaded: ScopedReport<TaxReturnsResponse>;
  owners: Owner[];
  /** Financial years with a paper of these people. */
  years: string[];
}

/** The tax papers of one person by `pan_id`, or of the family (""), with its HUFs without a PAN here. */
export function useTaxReturns(panId: string, shown: boolean): TaxReturnList {
  const loaded = useLoaded<TaxReturnsResponse>(shown ? "/api/tax-returns" : null, null);
  const owners = (loaded.data?.owners ?? []).filter((o) => !panId || o.pan_id === panId);
  return { loaded, owners, years: owners.flatMap((o) => o.years.map((y) => y.financial_year)) };
}

const AT_FILING: Record<Row["at_filing"]["outcome"], string> = {
  refund: "refund", paid: "extra tax paid", to_pay: "to pay", nothing: "Nothing due", not_known: "",
};

/** What filing the return settled: a refund, extra tax, or nothing. */
const AtFiling: React.FC<{ row: Row; privacy: boolean }> = ({ row, privacy }) => {
  const { outcome, amount, reason } = row.at_filing;
  if (outcome === "nothing") return <>{AT_FILING.nothing}</>;
  return (
    <>
      {outcome === "not_known" ? "—" : <Money value={amount} privacy={privacy} keepCurrency />}{" "}
      <div className="text-xs whitespace-normal text-ink-muted">{reason ?? AT_FILING[outcome]}</div>
    </>
  );
};

/** When and how the return was filed. */
const filedText = (row: Row) =>
  [row.filed_on && formatDayMonth(row.filed_on), row.form, row.revised && "Revised"].filter(Boolean).join(" · ");

const Documents: React.FC<{ row: Row }> = ({ row }) => (
  <>
    <div>{row.held.join(", ")}</div>
    {row.missing.length > 0 && <div className="text-ink-muted">Missing: {row.missing.join(", ")}</div>}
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

const OpenYear: React.FC<{ row: Row; label: string; onOpen: (id: number) => void }> = ({ row, label, onOpen }) => (
  <Button variant="link" size="sm" aria-label={`Open FY ${row.financial_year} of ${label}`} onClick={() => onOpen(row.id)}>
    FY {row.financial_year}
  </Button>
);

/** One year on a phone, where the table's columns don't fit. */
const YearCard: React.FC<{ row: Row; label: string; privacy: boolean; onOpen: (id: number) => void }> = ({
  row, label, privacy, onOpen,
}) => (
  <li className="space-y-1.5 border-t border-rule px-3 py-2.5 text-sm first:border-t-0">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <OpenYear row={row} label={label} onOpen={onOpen} />
      <ListBadge row={row} />
    </div>
    <p>
      Regime: <strong>{regimeName(row)}</strong>
      {row.regime_note && <span className="text-ink-muted"> · {row.regime_note}</span>}
    </p>
    <dl className="grid grid-cols-3 gap-x-3">
      <Fact name="Taxable income">
        <Money value={row.taxable_income} privacy={privacy} keepCurrency />
      </Fact>
      <Fact name="Tax">
        <Money value={row.tax} privacy={privacy} keepCurrency />
      </Fact>
      <Fact name="At filing">
        <AtFiling row={row} privacy={privacy} />
      </Fact>
    </dl>
    <div className="text-xs text-ink-muted">{filedText(row)}</div>
    <Documents row={row} />
  </li>
);

/** Fixed widths, so that every person's table has its columns at the same places. */
const COLUMNS = [
  ["Year", "cv-sticky-col w-[10%]"], ["Return", "w-[19%]"], ["Regime", "w-[14%]"], ["Taxable income", "num w-[12%]"],
  ["Tax", "num w-[10%]"], ["At filing", "num w-[12%]"], ["Documents", "w-[23%]"],
] as const;

const OwnerYears: React.FC<{ owner: Owner; privacy: boolean; onOpen: (id: number) => void }> = ({
  owner,
  privacy,
  onOpen,
}) => {
  const label = maskPanText(owner.label);
  return (
    <Card as="section">
      <div className="flex flex-wrap items-center gap-2 border-b border-rule px-3 py-2">
        <h2 className="text-lg font-semibold tracking-tight">{label}</h2>
        {owner.pan_id === null && <Badge tone="warning">PAN not in Chavanni</Badge>}
      </div>
      <ul className="md:hidden" aria-label={`Tax returns of ${label}, by year`}>
        {owner.years.map((row) => (
          <YearCard key={row.id} row={row} label={label} privacy={privacy} onOpen={onOpen} />
        ))}
      </ul>
      <div className="hidden overflow-x-auto md:block" tabIndex={0} role="region" aria-label={`Tax returns of ${label}, table`}>
        <table className="cv-ledger-table min-w-[960px] table-fixed" aria-label={`Tax returns of ${label}`}>
          <thead>
            <tr>
              {COLUMNS.map(([name, look]) => <th key={name} className={look}>{name}</th>)}
            </tr>
          </thead>
          <tbody>
            {owner.years.map((row) => (
              <tr key={row.id}>
                <td className="cv-sticky-col whitespace-nowrap">
                  <OpenYear row={row} label={label} onOpen={onOpen} />
                </td>
                <td>
                  <ListBadge row={row} />
                  <div className="text-xs text-ink-muted">{filedText(row) || "—"}</div>
                </td>
                <td>
                  {regimeName(row)}
                  {row.regime_note && (
                    <div className="text-xs whitespace-normal text-ink-muted">{row.regime_note}</div>
                  )}
                </td>
                <td className="num">
                  <Money value={row.taxable_income} privacy={privacy} keepCurrency />
                </td>
                <td className="num">
                  <Money value={row.tax} privacy={privacy} keepCurrency />
                </td>
                <td className="num">
                  <AtFiling row={row} privacy={privacy} />
                </td>
                <td className="text-sm">
                  <Documents row={row} />
                </td>
              </tr>
            ))}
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
}> = ({ returns: { loaded, owners }, panId, year, privacy }) => {
  const { data, failed, retry } = loaded;
  // A year that was opened closes when another one, or another person, is chosen above.
  const [opened, setOpened] = useState<{ id: number; year: string } | null>(null);
  const open = opened?.year === year && owners.some((o) => o.years.some((y) => y.id === opened.id)) ? opened.id : null;
  const listed = owners
    .map((o) => ({ ...o, years: o.years.filter((y) => !year || y.financial_year === year) }))
    .filter((o) => o.years.length > 0);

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
          {owners.length > 0 && listed.length === 0 && (
            <p className="text-ink-muted">No tax papers here for FY {year}.</p>
          )}
          {listed.map((owner) => (
            <OwnerYears
              key={owner.pan_id ?? owner.label}
              owner={owner}
              privacy={privacy}
              onOpen={(id) => setOpened({ id, year })}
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
