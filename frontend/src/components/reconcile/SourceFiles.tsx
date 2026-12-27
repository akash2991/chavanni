import React, { useState } from "react";
import type { components } from "../../api/schema";
import { useLoaded } from "../../hooks/useLoaded";
import { apiJson } from "../../lib/api";
import { formatDayMonth } from "../../lib/istDate";
import { screenText } from "../../lib/privacy";
import { sourceKindLabel } from "../../lib/sourceLabels";
import { errorText, Rupees } from "../bank/bankShared";
import { EmptyState } from "../common/EmptyState";
import { LoadError } from "../common/LoadError";
import { OriginalFileButton } from "../sources/OriginalFile";
import { Badge, Button, Callout, Card } from "../ui";

type Report = components["schemas"]["SourceFilesResponse"];
type SourceFile = Report["files"][number];
type Finding = SourceFile["differences"][number];
type Compared = Finding["values"][number];

const STATUS: Record<SourceFile["status"], { label: string; tone: "gain" | "warning" | "loss" | "neutral" }> = {
  verified: { label: "Verified", tone: "gain" },
  differs: { label: "Differs", tone: "loss" },
  original_changed: { label: "Original changed", tone: "loss" },
  original_missing: { label: "Original missing", tone: "warning" },
  unreadable: { label: "Can't be re-read", tone: "warning" },
  not_rechecked: { label: "Not re-checked", tone: "neutral" },
};
// What needs a person comes first.
const ORDER = Object.keys({
  differs: 0, original_changed: 0, original_missing: 0, unreadable: 0, not_rechecked: 0, verified: 0,
}) as SourceFile["status"][];

const checkedText = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });

const Value: React.FC<{ value: string | null; show: Compared["show"]; privacy: boolean }> = ({
  value, show, privacy,
}) => {
  if (value === null || value === "") return <>{value === null ? "—" : "blank"}</>;
  if (show === "money") return <Rupees value={value} privacy={privacy} />;
  return <>{show === "private" && privacy ? "Hidden in privacy mode" : value}</>;
};

const FindingItem: React.FC<{ finding: Finding; fileId: string | null; privacy: boolean }> = ({
  finding, fileId, privacy,
}) => (
  <li className="space-y-1">
    <div>
      {finding.row !== null && <span className="font-semibold">Row {finding.row}: </span>}
      {screenText(finding.text, privacy)}{" "}
      {fileId && finding.row !== null && <OriginalFileButton fileId={fileId} row={finding.row} />}
    </div>
    {finding.values.length > 0 && (
      <dl className="space-y-1 text-xs">
        {finding.values.map((v) => (
          <div key={v.field} className="grid grid-cols-2 gap-x-3 break-words [overflow-wrap:anywhere] sm:grid-cols-[8rem_1fr_1fr]">
            <dt className="col-span-2 text-ink-muted sm:col-span-1">{v.field}</dt>
            <dd>
              <span className="text-ink-muted">File: </span>
              <Value value={v.file} show={v.show} privacy={privacy} />
            </dd>
            <dd>
              <span className="text-ink-muted">Database: </span>
              <Value value={v.database} show={v.show} privacy={privacy} />
            </dd>
          </div>
        ))}
      </dl>
    )}
  </li>
);

const FileItem: React.FC<{ file: SourceFile; privacy: boolean }> = ({ file, privacy }) => (
  <li className="space-y-1.5 border-t border-rule px-4 py-3 text-sm first:border-t-0">
    <div className="flex items-start justify-between gap-3">
      <span className="min-w-0 font-semibold break-words [overflow-wrap:anywhere]">{file.file_name}</span>
      <Badge tone={STATUS[file.status].tone}>{STATUS[file.status].label}</Badge>
    </div>
    <div className="text-ink-muted">
      {[file.owner, file.kind === "ledger" ? sourceKindLabel(file.source) : file.source].filter(Boolean).join(" · ")}
      {file.period_from && file.period_to && (
        <> · {formatDayMonth(file.period_from)} to {formatDayMonth(file.period_to)}</>
      )}
      {" · "}
      {file.rows_in_file === null ? "" : `${file.rows_in_file} rows in the file, `}
      {file.rows_saved} in the database
    </div>
    {file.why && <p>{screenText(file.why, privacy)}</p>}
    {file.file_id && <OriginalFileButton fileId={file.file_id} />}
    {file.status === "original_missing" && (
      <p className="text-ink-muted">
        {file.kind === "ledger"
          ? "Run chavanni source-files repair with the folder that has it."
          : "Import the same file again in Bank to keep a copy. No transaction is added twice."}
      </p>
    )}
    {file.differences.length > 0 && (
      <ul className="space-y-2 border-l-2 border-loss pl-3">
        {file.differences.map((d, i) => (
          <FindingItem key={i} finding={d} fileId={file.file_id} privacy={privacy} />
        ))}
      </ul>
    )}
    {file.explained.length > 0 && (
      <details>
        <summary className="cursor-pointer text-ink-muted">
          {file.explained.length} {file.explained.length === 1 ? "row isn't" : "rows aren't"} as in the file, for a
          known reason
        </summary>
        <ul className="mt-1 space-y-1 pl-3">
          {file.explained.map((d, i) => (
            <FindingItem key={i} finding={d} fileId={file.file_id} privacy={privacy} />
          ))}
        </ul>
      </details>
    )}
    {file.notes.map((n) => (
      <p key={n} className="text-ink-muted">
        {n}
      </p>
    ))}
  </li>
);

/** Does the database still say what the imported files say? */
export const SourceFiles: React.FC<{
  /** Only this person's files; undefined for the family. */
  ownerLabel?: string;
  privacy: boolean;
  onImportStatements: () => void;
}> = ({
  ownerLabel, privacy, onImportStatements,
}) => {
  const { data: loaded, failed, retry } = useLoaded<Report>("/api/source-files", 0);
  const [fresh, setFresh] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const report = fresh ?? loaded;
  const check = async () => {
    setBusy(true);
    setError(null);
    try {
      setFresh(await apiJson<Report>("/api/source-files/verify", { method: "POST" }));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  if (failed && !report) {
    return <LoadError title="Source files couldn't be loaded" message={failed} onRetry={retry} />;
  }
  if (!report) return <Card className="h-64 animate-pulse" aria-busy="true" />;
  // A file can hold several people's rows; its owner then names them all.
  const shown = (row: { owner: string }) => !ownerLabel || row.owner.split(", ").includes(ownerLabel);
  const mine = report.files.filter(shown);
  const typed = report.typed_by_hand.filter(shown);
  const verified = mine.filter((f) => f.status === "verified").length;
  const files = [...mine].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
  const checkButton = (
    <Button variant="primary" loading={busy} onClick={() => void check()}>
      {report.checked_at ? "Check again" : "Check all files"}
    </Button>
  );
  return (
    <div className="space-y-4">
      {report.checked_at ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div role="status">
            <div className="font-semibold">
              {mine.length === 0 ? "No files to check" : `${verified} of ${mine.length} files verified`}
              {ownerLabel && ` for ${ownerLabel}`}
            </div>
            <div className="text-sm text-ink-muted">Last checked {checkedText(report.checked_at)}</div>
          </div>
          {checkButton}
        </div>
      ) : (
        <EmptyState title="Not checked yet" action={checkButton}>
          Every file you imported is read again and compared, row by row, with what is saved. Nothing is changed.
          It can take a minute.
        </EmptyState>
      )}
      {error && <Callout tone="error">{error}</Callout>}
      {report.changed_since && (
        <Callout tone="warning">Your data has changed since this check. Check again for the current state.</Callout>
      )}
      {!report.keeps_originals && (
        <Callout tone="warning">
          Keeping original files is turned off in Settings → Original statements, so new files can&apos;t be checked
          later.
        </Callout>
      )}
      {files.length > 0 && (
        <Card as="section">
          <ul aria-label="Source files">
            {files.map((f, i) => (
              <FileItem key={`${f.kind}-${f.file_name}-${f.owner}-${i}`} file={f} privacy={privacy} />
            ))}
          </ul>
        </Card>
      )}
      {report.checked_at && mine.length === 0 && (
        <Card className="p-5 text-ink-muted">
          No file has been imported{ownerLabel ? ` for ${ownerLabel}` : ""} yet.{" "}
          <Button variant="link" size="sm" onClick={onImportStatements}>
            Add bank statements →
          </Button>
        </Card>
      )}
      {typed.length > 0 && (
        <Card as="section" className="space-y-2 p-4 text-sm">
          <h2 className="text-lg font-semibold">Typed by hand</h2>
          <p className="text-ink-muted">No file backs these entries, so check them yourself.</p>
          <ul className="space-y-1.5">
            {typed.map((t, i) => (
              <li key={i} className="flex items-start justify-between gap-3">
                <span className="min-w-0 break-words">
                  {screenText(t.text, privacy)}
                  <span className="block text-xs text-ink-muted">
                    {[t.day && formatDayMonth(t.day), t.owner].filter(Boolean).join(" · ")}
                  </span>
                </span>
                {t.amount !== null && (
                  <span className="shrink-0">
                    <Rupees value={t.amount} privacy={privacy} />
                  </span>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}
      <p className="text-sm text-ink-muted">
        Verified means the database says exactly what the file says. It can&apos;t tell that a file you never
        added is missing. The automatic backups hold the database only, not these files; an encrypted backup
        holds both.
      </p>
    </div>
  );
};
