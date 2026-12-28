import React, { useState } from "react";
import type { components } from "../../api/schema";
import { buttonClass, Callout, Card, Select } from "../../components/ui";
import { Download } from "../../components/ui/icons";
import { useLoaded } from "../../hooks/useLoaded";
import { apiFetch } from "../../lib/api";
import { downloadBlob, filenameFromDisposition } from "../../lib/download";
import { panOptionLabel } from "../../lib/pan";

type GainsResponse = components["schemas"]["GainsResponse"];

export interface ExportsProps {
  pans: components["schemas"]["PanDto"][];
  /** The person and year chosen for the whole app, so an export has what the page before it showed. */
  selectedPan: string;
  onSelectPan: (panId: string) => void;
  availableFys: string[];
  selectedFy: string;
  onSelectFy: (fy: string) => void;
  sampleMode: boolean;
  privacy: boolean;
}

const Row: React.FC<{
  title: string;
  about: React.ReactNode;
  /** Null when a person must be chosen first. */
  href: string | null;
  /** The name to save as, or a handler that saves the file itself. */
  save: string | ((event: React.MouseEvent<HTMLAnchorElement>) => void);
  children?: React.ReactNode;
}> = ({ title, about, href, save, children }) => (
  <li className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-rule px-4 py-3 first:border-t-0">
    <div className="min-w-0 flex-1 basis-60">
      <h3 className="text-base font-semibold">{title}</h3>
      <p className="text-sm text-ink-muted">{about}</p>
      {children}
    </div>
    {href ? (
      <a
        href={href}
        {...(typeof save === "string" ? { download: save } : { onClick: save })}
        aria-label={`Download: ${title}`}
        className={buttonClass("secondary", "md")}
      >
        <Download />
        <span>Download</span>
      </a>
    ) : (
      <span className="text-sm text-ink-muted">Choose a person first</span>
    )}
  </li>
);

const PackStatus: React.FC<{ fy: string; panId: string }> = ({ fy, panId }) => {
  const { data, failed } = useLoaded<GainsResponse>(
    `/api/gains?${new URLSearchParams({ fy, pan_id: panId })}`,
    fy
  );
  if (failed) return <p className="text-sm text-warning">What it is missing couldn&apos;t be checked.</p>;
  if (!data) return <p className="text-sm text-ink-muted">Checking what is missing…</p>;
  const missing = data.tax_pack_missing_count;
  return (
    <p data-testid="tax-pack-status" className={data.tax_pack_complete ? "text-sm text-gain" : "text-sm text-warning"}>
      {data.tax_pack_complete ? "Complete" : `Incomplete: ${missing} ${missing === 1 ? "thing" : "things"} missing`}
    </p>
  );
};

/** Every file Chavanni can write. */
export const Exports: React.FC<ExportsProps> = ({
  pans, selectedPan, onSelectPan, availableFys, selectedFy, onSelectFy, sampleMode,
}) => {
  const [error, setError] = useState<string | null>(null);
  const prefix = sampleMode ? "chavanni_sample" : "chavanni";
  // With one person there is nobody to choose.
  const person = selectedPan || (pans.length === 1 ? pans[0].pan_id : "");
  const taxQs = new URLSearchParams({ fy: selectedFy, ...(person && { pan_id: person }) });

  // Fetched here, so a refusal is shown on this page and not in its place.
  const savePack = async (event: React.MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    setError(null);
    try {
      const response = await apiFetch(`/api/tax-pack.zip?${taxQs}`, { credentials: "same-origin" });
      if (!response.ok) {
        const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
        const reason = typeof body?.detail === "string" && body.detail.trim();
        setError(
          reason
            ? `Could not download the tax pack: ${reason}`
            : `Could not download the tax pack (HTTP ${response.status}).`
        );
        return;
      }
      downloadBlob(
        await response.blob(),
        filenameFromDisposition(response.headers.get("Content-Disposition"), `chavanni-tax-pack-${selectedFy}.zip`)
      );
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Could not download the tax pack.");
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Select
          label="Person"
          className="w-full sm:w-64"
          value={person}
          onValueChange={onSelectPan}
          options={[
            ...(pans.length === 1 ? [] : [{ value: "", label: "Family (All PANs)" }]),
            ...pans.map((p) => ({ value: p.pan_id, label: panOptionLabel(p) })),
          ]}
        />
        <Select
          label="Financial Year"
          className="w-full sm:w-52"
          value={selectedFy}
          onValueChange={onSelectFy}
          options={availableFys.map((fy) => ({ value: fy, label: `FY ${fy} (Apr–Mar)` }))}
        />
      </div>
      {error && <Callout tone="error">{error}</Callout>}
      <Card as="section" aria-labelledby="export-tax">
        <h2 id="export-tax" className="px-4 pt-3 text-lg font-semibold">
          Tax, FY {selectedFy}
        </h2>
        <ul>
          <Row
            title="Tax pack"
            about="A printable summary with gains, Schedule 112A, income and foreign assets, in one zip. For one person."
            href={person ? `/api/tax-pack.zip?${taxQs}` : null}
            save={(event) => void savePack(event)}
          >
            {person && <PackStatus fy={selectedFy} panId={person} />}
          </Row>
          <Row
            title="Schedule 112A"
            about="A CSV of long-term sales of shares and equity funds. For one person."
            href={person ? `/api/gains/schedule-112a.csv?${taxQs}` : null}
            save={`${prefix}_schedule_112a_${selectedFy}.csv`}
          />
          <Row
            title="Dividends and interest"
            about="A CSV of the year's income."
            href={`/api/income.csv?${taxQs}`}
            save={`${prefix}_income_${selectedFy}.csv`}
          />
        </ul>
      </Card>
      <Card as="section" aria-labelledby="export-ledger">
        <h2 id="export-ledger" className="px-4 pt-3 text-lg font-semibold">
          Ledger
        </h2>
        <ul>
          <Row
            title="Transactions"
            about="A CSV of every transaction, for a spreadsheet. For the person chosen above, or the family."
            href={`/api/export/ledger.csv${person ? `?pan_id=${encodeURIComponent(person)}` : ""}`}
            save={`${prefix}_ledger.csv`}
          />
          <Row
            title="Full ledger archive"
            about="Everything needed to import the ledger into another Chavanni: history, corporate actions and choices. Always the whole family."
            href="/api/export/ledger.zip"
            save={`${prefix}_ledger.zip`}
          />
        </ul>
      </Card>
      <p className="text-sm text-ink-muted">
        Backups, encrypted copies and diagnostics are in{" "}
        <a href="#settings?tab=system" className="text-accent underline">
          Settings → Sync &amp; Backups
        </a>
        .
      </p>
    </div>
  );
};
