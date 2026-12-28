import React, { useState } from "react";
import type { components } from "../../api/schema";
import { Money } from "../../components/money/Money";
import { Badge, Button, Callout, Card } from "../../components/ui";
import { useLoaded } from "../../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { maskPanText } from "../../lib/pan";
import { FiledBadge, regimeName, TaxReturnYear } from "./TaxReturnYear";

type TaxReturnsResponse = components["schemas"]["TaxReturnsResponse"];
type Owner = components["schemas"]["TaxReturnOwnerDto"];
type Row = components["schemas"]["TaxReturnRowDto"];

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
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`Tax returns of ${label}, table`}>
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
                  <Button
                    variant="link"
                    size="sm"
                    aria-label={`Open FY ${row.financial_year} of ${label}`}
                    onClick={() => onOpen(row.id)}
                  >
                    FY {row.financial_year}
                  </Button>
                </td>
                <td className="min-w-[180px]">
                  <FiledBadge row={row} />
                  <div className="text-xs text-ink-muted">
                    {[
                      row.filed_on && formatDayMonth(row.filed_on),
                      row.form,
                      row.revised && "Revised",
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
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
                  <div>{row.held.join(", ")}</div>
                  {row.missing.length > 0 && (
                    <div className="text-ink-muted">Missing: {row.missing.join(", ")}</div>
                  )}
                  {row.lower_lines > 0 && (
                    <div className="text-warning">
                      {row.lower_lines === 1 ? "1 income line is" : `${row.lower_lines} income lines are`}{" "}
                      lower in the return
                    </div>
                  )}
                  {row.not_adding_up > 0 && (
                    <div className="text-warning">
                      {row.not_adding_up === 1 ? "1 document doesn't" : `${row.not_adding_up} documents don't`}{" "}
                      add up
                    </div>
                  )}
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
  const owners = (data?.owners ?? []).filter((o) => !panId || o.pan_id === panId);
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
        owners.map((owner) => (
          <OwnerYears
            key={owner.pan_id ?? owner.label}
            owner={owner}
            privacy={privacy}
            onOpen={setOpenId}
          />
        ))
      )}
      <p className="text-sm text-ink-muted">
        This compares documents. It isn&apos;t tax advice: ask your CA about any difference.
      </p>
    </div>
  );
};
