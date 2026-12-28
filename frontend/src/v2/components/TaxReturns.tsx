import React, { useState } from "react";
import type { components } from "../../api/schema";
import { Money } from "../../components/money/Money";
import { Badge, Button, Callout, Card, Select } from "../../components/ui";
import { useLoaded } from "../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { maskPanText } from "../../lib/pan";
import { FamilyRent } from "./FamilyRent";
import { Fact } from "./FigureCard";
import { ListBadge, regimeName, TaxReturnYear } from "./TaxReturnYear";

type TaxReturnsResponse = components["schemas"]["TaxReturnsResponse"];
type Owner = components["schemas"]["TaxReturnOwnerDto"];
type Row = components["schemas"]["TaxReturnRowDto"];

const ALL_YEARS = "all";

const RefundOrPayable: React.FC<{ row: Row; privacy: boolean }> = ({ row, privacy }) => {
  if (row.refund !== null) return <Money value={row.refund} privacy={privacy} keepCurrency />;
  if (row.payable === null) return <>—</>;
  return (
    <>
      <Money value={row.payable} privacy={privacy} keepCurrency />
      <div className="text-xs text-ink-muted">to pay</div>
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
      <Fact name="Total income">
        <Money value={row.total_income} privacy={privacy} keepCurrency />
      </Fact>
      <Fact name="Tax">
        <Money value={row.tax} privacy={privacy} keepCurrency />
      </Fact>
      <Fact name="Refund">
        <RefundOrPayable row={row} privacy={privacy} />
      </Fact>
    </dl>
    <div className="text-xs text-ink-muted">{filedText(row)}</div>
    <Documents row={row} />
  </li>
);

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
        <table className="cv-ledger-table" aria-label={`Tax returns of ${label}`}>
          <thead>
            <tr>
              <th className="cv-sticky-col">Year</th>
              <th>Return</th>
              <th>Regime</th>
              <th className="num">Total income</th>
              <th className="num">Tax</th>
              <th className="num">Refund</th>
              <th>Documents</th>
            </tr>
          </thead>
          <tbody>
            {owner.years.map((row) => (
              <tr key={row.id}>
                <td className="cv-sticky-col whitespace-nowrap">
                  <OpenYear row={row} label={label} onOpen={onOpen} />
                </td>
                <td className="min-w-[180px]">
                  <ListBadge row={row} />
                  <div className="text-xs text-ink-muted">{filedText(row) || "—"}</div>
                </td>
                <td className="min-w-[110px]">
                  {regimeName(row)}
                  {row.regime_note && (
                    <div className="max-w-[180px] text-xs whitespace-normal text-ink-muted">{row.regime_note}</div>
                  )}
                </td>
                <td className="num">
                  <Money value={row.total_income} privacy={privacy} keepCurrency />
                </td>
                <td className="num">
                  <Money value={row.tax} privacy={privacy} keepCurrency />
                </td>
                <td className="num">
                  <RefundOrPayable row={row} privacy={privacy} />
                </td>
                <td className="min-w-[220px] text-sm">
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
  /** `pan_id` of one person; "" for the family, which also shows HUFs without a PAN here. */
  panId: string;
  privacy: boolean;
}> = ({ panId, privacy }) => {
  const { data, failed, retry } = useLoaded<TaxReturnsResponse>("/api/tax-returns", null);
  const [openId, setOpenId] = useState<number | null>(null);
  const [chosenYear, setYear] = useState(ALL_YEARS);
  const owners = (data?.owners ?? []).filter((o) => !panId || o.pan_id === panId);
  const years = [...new Set(owners.flatMap((o) => o.years.map((y) => y.financial_year)))].sort().reverse();
  // The choice is kept while another person, without a return for that year, is on screen.
  const year = years.includes(chosenYear) ? chosenYear : ALL_YEARS;
  const listed = owners
    .map((o) => ({ ...o, years: o.years.filter((y) => year === ALL_YEARS || y.financial_year === year) }))
    .filter((o) => year === ALL_YEARS || o.years.length > 0);
  const open = owners.some((o) => o.years.some((y) => y.id === openId)) ? openId : null;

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
          <Button size="sm" variant="ghost" onClick={() => setOpenId(null)}>
            All years
          </Button>
          <TaxReturnYear key={open} id={open} privacy={privacy} />
        </>
      ) : (
        <>
          {years.length > 1 && (
            <div className="w-52">
              <Select
                label="Financial Year"
                value={year}
                onValueChange={setYear}
                options={[
                  { value: ALL_YEARS, label: "All years" },
                  ...years.map((fy) => ({ value: fy, label: `FY ${fy} (Apr–Mar)` })),
                ]}
              />
            </div>
          )}
          {data && <FamilyRent key={panId} owner={panId} year={year === ALL_YEARS ? "" : year} privacy={privacy} />}
          {listed.map((owner) => (
            <OwnerYears
              key={owner.pan_id ?? owner.label}
              owner={owner}
              privacy={privacy}
              onOpen={setOpenId}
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
