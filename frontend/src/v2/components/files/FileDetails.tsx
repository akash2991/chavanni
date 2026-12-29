import React from "react";
import type { components } from "../../../api/schema";
import { formatDayMonth, formatIst } from "../../../lib/istDate";
import { maskPanText } from "../../../lib/pan";
import { screenText } from "../../../lib/privacy";
import { count, dayRange } from "../bank/bankText";
import { Rupees } from "../bank/bankShared";
import { OriginalFileButton } from "../sources/OriginalFile";
import type { FileRow } from "./fileRows";

type Finding = components["schemas"]["SourceFindingDto"];
type Compared = Finding["values"][number];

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

/** What to do about a status, or why the file has it, when the check itself doesn't say. */
function about(file: FileRow, everChecked: boolean): string | null {
  if (file.status === "undone") return "This import was undone, so nothing from this file counts. Read it again to add it back.";
  if (file.status === "original_missing") {
    return file.kind === "ledger"
      ? "Run chavanni source-files repair with the folder that has it."
      : "Import the same file again to keep a copy. No transaction is added twice.";
  }
  if (file.status === "not_checked") {
    return everChecked ? "It was added after the last check. Check all files again to include it." : "Check all files to compare it with your data.";
  }
  if (file.kind === "tax" || file.kind === "insurance") return "The check doesn't read tax and insurance papers, only statements and exports.";
  return null;
}

/** Every "—" in the row, with its reason. */
function unknowns(file: FileRow): string[] {
  return [
    file.people.length === 0 && "The person isn't known: the file and its entries don't say whose it is.",
    !file.from && (file.kind === "insurance" ? "A policy's papers have no period of their own." : "The period isn't known: no dated entry came from this file."),
    !file.addedAt && "The day it was added isn't kept for this kind of file.",
  ].filter((text): text is string => Boolean(text));
}

/** What the row has no room for: what the check found, and what the import left out. */
export const FileDetails: React.FC<{ file: FileRow; name: string; everChecked: boolean; privacy: boolean }> = ({
  file, name, everChecked, privacy,
}) => {
  const { check, imported } = file;
  const help = about(file, everChecked);
  const entries = check && file.status !== "undone"
    ? `${check.rows_in_file === null ? "" : `${count(check.rows_in_file, "row")} in the file, `}${check.rows_saved.toLocaleString("en-IN")} in the database`
    : imported && `${count(imported.event_count, "entry", "entries")} in the database`;
  const notAdded = imported?.rows_not_added ?? [];
  return (
    <div className="space-y-1.5 text-sm wrap-anywhere">
      <p className="text-ink-muted">
        {[
          file.from && file.to && dayRange(file.from, file.to), entries, file.addedAt && `Added ${formatIst(file.addedAt)}`,
          imported && `Import #${imported.id}`,
        ].filter(Boolean).join(" · ")}
      </p>
      {check?.why && file.status !== "undone" && <p>{screenText(check.why, privacy)}</p>}
      {help && <p className={check ? "text-ink-muted" : undefined}>{help}</p>}
      {notAdded.length > 0 && (
        <div>
          <p className="font-semibold">{count(notAdded.length, "row")} not added</p>
          <ul aria-label={`Rows not added from ${name}`} className="list-disc space-y-1 pl-5">
            {notAdded.map((text, i) => (
              <li key={i}>{screenText(text, privacy)}</li>
            ))}
          </ul>
        </div>
      )}
      {check && check.differences.length > 0 && (
        <ul aria-label={`Differences in ${name}`} className="space-y-2 border-l-2 border-loss pl-3">
          {check.differences.map((d, i) => (
            <FindingItem key={i} finding={d} fileId={file.fileId} privacy={privacy} />
          ))}
        </ul>
      )}
      {check && check.explained.length > 0 && (
        <details>
          <summary className="cursor-pointer text-ink-muted">
            {check.explained.length} {check.explained.length === 1 ? "row isn't" : "rows aren't"} as in the file, for a
            known reason
          </summary>
          <ul className="mt-1 space-y-1 pl-3">
            {check.explained.map((d, i) => (
              <FindingItem key={i} finding={d} fileId={file.fileId} privacy={privacy} />
            ))}
          </ul>
        </details>
      )}
      {[...(check?.notes ?? []), ...unknowns(file)].map((n) => (
        <p key={n} className="text-ink-muted">{n}</p>
      ))}
    </div>
  );
};

/** Entries no file backs. */
export const TypedEntry: React.FC<{ entry: components["schemas"]["SourceTypedDto"]; privacy: boolean }> = ({ entry, privacy }) => (
  <li className="flex items-start justify-between gap-3 border-t border-rule px-3 py-2 first:border-t-0 sm:px-4">
    <span className="min-w-0 break-words">
      {screenText(entry.text, privacy)}
      <span className="block text-xs text-ink-muted">
        {[entry.day && formatDayMonth(entry.day), entry.owner && maskPanText(entry.owner)].filter(Boolean).join(" · ")}
      </span>
    </span>
    {entry.amount !== null && (
      <span className="shrink-0">
        <Rupees value={entry.amount} privacy={privacy} />
      </span>
    )}
  </li>
);
