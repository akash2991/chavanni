import React from "react";
import type { components } from "../../api/schema";
import { Money } from "../../components/money/Money";
import { OriginalFileButton } from "./sources/OriginalFile";
import { Badge, Button, Callout, Card } from "../../components/ui";
import type { Tone } from "../../components/ui/Badge";
import { useLoaded } from "../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { IncomeSteps } from "./IncomeSteps";
import { ArrowDownLeft, ArrowUpRight } from "./icons";
import { maskPanText } from "../../lib/pan";

type Detail = components["schemas"]["TaxReturnDetailResponse"];
type Row = components["schemas"]["TaxReturnRowDto"];
type Line = components["schemas"]["TaxComparisonLineDto"];
type Figure = components["schemas"]["TaxFigureDto"];
type TaxDocument = components["schemas"]["TaxDocumentDto"];

const STATUS: Record<Row["status"], { label: string; tone: Tone }> = {
  matched: { label: "Filed", tone: "gain" },
  named: { label: "Acknowledgment missing", tone: "warning" },
  differs: { label: "Filed, computation differs", tone: "warning" },
  no_computation: { label: "Filed, no computation held", tone: "neutral" },
  assumed: { label: "Acknowledgment missing", tone: "warning" },
  which_not_known: { label: "Acknowledgment missing, version not known", tone: "warning" },
  not_known: { label: "Not known if filed", tone: "warning" },
};

export const regimeName = (row: Row): string =>
  row.regime === null ? "—" : row.regime === "new" ? "New" : "Old";

/** A refund is money coming in, and tax paid or to pay is money going out. The words tell those two apart. */
export const Outcome: React.FC<{ of: Row["at_filing"]["outcome"]; children: React.ReactNode }> = ({ of, children }) => {
  if (of === "nothing" || of === "not_known") return <>{children}</>;
  const Icon = of === "refund" ? ArrowDownLeft : ArrowUpRight;
  return (
    <span className={`inline-flex items-center gap-1 ${of === "refund" ? "text-gain" : "text-loss"}`}>
      <Icon aria-hidden className="size-4 shrink-0" />
      {children}
    </span>
  );
};

export const FiledBadge: React.FC<{ row: Row }> = ({ row }) => (
  <Badge tone={STATUS[row.status].tone}>{STATUS[row.status].label}</Badge>
);

/** The badge in the list of years, whose Documents column already names a missing acknowledgment. */
export const ListBadge: React.FC<{ row: Row }> = ({ row }) => {
  if (row.status === "assumed" || row.status === "named") return null;
  if (row.status === "which_not_known") return <Badge tone="warning">Version not known</Badge>;
  return <FiledBadge row={row} />;
};

const NO_FIGURE: Record<Figure["state"], { text: string; why: string }> = {
  listed: { text: "—", why: "The document has this line without an amount" },
  not_listed: { text: "Not listed", why: "The document is here and doesn't have this" },
  no_paper: { text: "—", why: "No document for this here" },
  not_reported: { text: "—", why: "The tax department doesn't give this figure" },
};

const FigureCell: React.FC<{ figure: Figure; privacy: boolean }> = ({ figure, privacy }) => (
  <td className="num">
    {figure.amount !== null ? (
      <Money value={figure.amount} privacy={privacy} keepCurrency />
    ) : (
      <span className="text-ink-muted whitespace-nowrap" title={NO_FIGURE[figure.state].why}>
        {NO_FIGURE[figure.state].text}
      </span>
    )}
  </td>
);

const OwnCell: React.FC<{ line: Line; privacy: boolean }> = ({ line, privacy }) => (
  <td className="num">
    {line.ledger === null && line.bank === null && <span className="text-ink-muted">—</span>}
    {line.ledger !== null && <Money value={line.ledger} privacy={privacy} keepCurrency />}
    {line.bank !== null && (
      <div>
        <Money value={line.bank} privacy={privacy} keepCurrency />
        <div className="text-xs font-normal text-ink-muted">in bank statements</div>
      </div>
    )}
  </td>
);

const Comparison: React.FC<{ lines: Line[]; privacy: boolean }> = ({ lines, privacy }) => (
  <Card as="section">
    <h3 className="px-3 py-2 font-semibold">Side by side</h3>
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Side by side, table">
      <table className="cv-ledger-table" aria-label="Side by side">
        <thead>
          <tr>
            <th className="cv-sticky-col">Line</th>
            <th className="num">Tax department</th>
            <th className="num">Your return</th>
            <th className="num">Return less department</th>
            <th className="num">Chavanni</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line) => (
            <React.Fragment key={line.code}>
              <tr>
                <td className="cv-sticky-col">
                  {line.label}
                  {line.filed_lower && (
                    <div>
                      <Badge tone="warning">Return is lower</Badge>
                    </div>
                  )}
                </td>
                <FigureCell figure={line.official} privacy={privacy} />
                <FigureCell figure={line.filed} privacy={privacy} />
                <td className="num">
                  {line.difference !== null && (
                    <Money value={line.difference} privacy={privacy} signed keepCurrency />
                  )}
                </td>
                <OwnCell line={line} privacy={privacy} />
              </tr>
              {line.notes.length > 0 && (
                <tr>
                  <td colSpan={5} className="text-sm text-ink-muted">
                    {line.notes.map((note) => (
                      <p key={note} className="max-w-[300px] whitespace-normal sm:max-w-prose">
                        {note}
                      </p>
                    ))}
                  </td>
                </tr>
              )}
            </React.Fragment>
          ))}
        </tbody>
      </table>
    </div>
    <p className="px-3 py-2 text-sm text-ink-muted">
      The department&apos;s income is from the TIS, and tax deducted is from Form 26AS. The return is
      the computation shown below.
    </p>
  </Card>
);

const Amounts: React.FC<{
  title: string;
  lines: Detail["return_lines"];
  privacy: boolean;
  /** What the last line is, when it is what filing settled. */
  outcome?: Row["at_filing"]["outcome"];
  children?: React.ReactNode;
}> = ({ title, lines, privacy, outcome = "nothing", children }) => (
  <Card as="section" aria-label={title}>
    <h3 className="border-b border-rule px-3 py-2 font-semibold">{title}</h3>
    <dl className="divide-y divide-rule">
      {lines.map((line, i) => (
        <div key={`${line.code}-${i}`} className="flex justify-between gap-4 px-3 py-1.5">
          <dt className="min-w-0 break-words">{line.label}</dt>
          <dd className="num shrink-0 tabular-nums">
            <Outcome of={i === lines.length - 1 ? outcome : "nothing"}>
              <Money value={line.amount} privacy={privacy} keepCurrency />
            </Outcome>
          </dd>
        </div>
      ))}
    </dl>
    {children}
  </Card>
);

/** How everything earned becomes the taxable income, and the tax on it. */
const Income: React.FC<{ data: Detail; privacy: boolean }> = ({ data, privacy }) => {
  const { row, income_steps, no_income_steps, business_receipts, other_exempt_income } = data;
  const why = row.total_income_note ?? no_income_steps;
  const notes = (
    <>
      {why && <p>{why}</p>}
      {business_receipts !== null && (
        <p>
          Business receipts: <Money value={business_receipts} privacy={privacy} keepCurrency />. Only the income from
          them counts.
        </p>
      )}
      {other_exempt_income !== null && (
        <p>
          Other exempt income, not included: <Money value={other_exempt_income} privacy={privacy} keepCurrency />
        </p>
      )}
    </>
  );
  if (income_steps.length > 0) {
    return (
      <div className="min-w-0 space-y-1">
        <IncomeSteps steps={income_steps} tax={row.tax} privacy={privacy} />
        <div className="px-3 text-sm text-ink-muted">{notes}</div>
      </div>
    );
  }
  const lines = [
    { code: "total", label: "Total income", amount: row.total_income },
    { code: "taxable", label: "Taxable income", amount: row.taxable_income },
    { code: "tax", label: "Tax", amount: row.tax },
  ];
  return (
    <Amounts title="From income to tax" lines={lines} privacy={privacy}>
      <div className="space-y-1 px-3 py-2 text-sm text-ink-muted">{notes}</div>
    </Amounts>
  );
};

/** How the tax deducted and paid in advance was settled when the return was filed. */
const Settled: React.FC<{ data: Detail; privacy: boolean }> = ({ data, privacy }) => {
  const { outcome, reason } = data.row.at_filing;
  return (
    <Amounts title="At filing" lines={data.filing_steps} privacy={privacy} outcome={outcome}>
      <div className="space-y-1 px-3 py-2 text-sm text-ink-muted empty:hidden">
        {reason && <p>Not known. {reason}</p>}
        {data.paid_in_bank_on && <p>Seen in the bank, {formatDayMonth(data.paid_in_bank_on)}.</p>}
        {outcome === "to_pay" && <p>Nothing here shows that it was paid.</p>}
        {data.computation_paid !== null && (
          <p>
            The computation has <Money value={data.computation_paid} privacy={privacy} keepCurrency /> as paid at
            filing. The acknowledgment is of the return that was filed, so its figures are used.
          </p>
        )}
      </div>
    </Amounts>
  );
};

const Papers: React.FC<{ documents: TaxDocument[]; privacy: boolean }> = ({ documents, privacy }) => (
  <Card as="section">
    <h3 className="border-b border-rule px-3 py-2 font-semibold">Documents</h3>
    <ul className="divide-y divide-rule">
      {documents.map((doc) => (
        <li key={doc.file_id} className="space-y-1 px-3 py-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold">{doc.kind_label}</span>
            {doc.revised && <Badge>Revised</Badge>}
            {doc.shown && <Badge tone="accent">Used above</Badge>}
            <OriginalFileButton fileId={doc.file_id} />
          </div>
          <div className="text-sm break-words text-ink-muted">
            {[
              maskPanText(doc.file_name),
              doc.printed_on && `dated ${formatDayMonth(doc.printed_on)}`,
              doc.filed_on && `filed ${formatDayMonth(doc.filed_on)}`,
              doc.ack_number && `acknowledgment ${privacy ? "••••••" : doc.ack_number}`,
            ]
              .filter(Boolean)
              .join(" · ")}
          </div>
          {doc.problems.map((problem) => (
            <p key={`${problem.page}-${problem.line}`} className="text-sm text-warning">
              Page {problem.page}: {problem.line} doesn&apos;t add up. The parts come to{" "}
              <Money value={problem.adds_to} privacy={privacy} keepCurrency />, and it prints{" "}
              <Money value={problem.printed} privacy={privacy} keepCurrency />.
            </p>
          ))}
        </li>
      ))}
    </ul>
  </Card>
);

/** One person's year: the tax department's figures, the return's, and Chavanni's own. */
export const TaxReturnYear: React.FC<{ id: number; privacy: boolean }> = ({ id, privacy }) => {
  const { data, failed, retry } = useLoaded<Detail>(`/api/tax-returns/${id}`, null);
  if (failed) {
    return (
      <Callout
        tone="error"
        title="This year couldn't be loaded"
        action={
          <Button size="sm" onClick={retry}>
            Try again
          </Button>
        }
      >
        {failed}
      </Callout>
    );
  }
  if (!data) return <p className="text-ink-muted">Loading the year…</p>;
  const { row } = data;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-semibold tracking-tight">
          {maskPanText(data.owner_label)}, FY {row.financial_year}
        </h2>
        <span className="text-sm text-ink-muted">Assessment year {row.assessment_year}</span>
        <FiledBadge row={row} />
      </div>
      <p className="text-sm">
        Tax regime: <strong>{regimeName(row)}</strong>
        {row.regime_note && <span className="text-ink-muted"> · {row.regime_note}</span>}
      </p>
      {row.status === "differs" && (
        <Callout tone="warning" title="No computation here is the return that was filed">
          The acknowledgment has another {data.disagreements.join(", ")}. The totals are from the
          acknowledgment, and the lines below from the newest computation.
        </Callout>
      )}
      {(row.status === "assumed" || row.status === "named") && (
        <Callout tone="warning" title="Acknowledgment missing">
          The computation&apos;s figures are taken as filed.
        </Callout>
      )}
      {row.status === "which_not_known" && (
        <Callout tone="warning" title="Acknowledgment missing, and it isn't known which version was filed">
          The figures are from a computation that may not be the filed one. The ITR acknowledgment settles it.
        </Callout>
      )}
      {row.status === "not_known" && (
        <Callout tone="warning" title="Nothing here says this return was filed">
          Add the ITR acknowledgment or the tax computation.
        </Callout>
      )}
      {data.notes.length > 0 && (
        <ul className="space-y-1 text-sm text-ink-muted">
          {data.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      <div className="grid items-start gap-3 lg:grid-cols-2">
        <Income data={data} privacy={privacy} />
        <Settled data={data} privacy={privacy} />
      </div>
      <Comparison lines={data.lines} privacy={privacy} />
      {data.return_lines.length > 0 && (
        <Amounts title="The computation, line by line" lines={data.return_lines} privacy={privacy} />
      )}
      <Papers documents={data.documents} privacy={privacy} />
    </div>
  );
};
