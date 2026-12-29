import React, { useEffect, useRef, useState } from "react";
import { EmptyState } from "../../../components/common/EmptyState";
import { Button, Callout, Card, cx, Input, Select } from "../../../components/ui";
import type { InboxImportState } from "../../../hooks/useInboxImport";
import { apiJson } from "../../../lib/api";
import { count } from "../bank/bankText";
import type { InboxPageProps } from "../../../lib/inbox";
import { formatIstTimeOrDay } from "../../../lib/istDate";
import { screenText } from "../../../lib/privacy";
import { useLoaded } from "../../hooks/useLoaded";
import { errorText } from "../bank/bankShared";
import { FilesLink } from "../FilesLink";
import { LoadError } from "../LoadError";
import { Pager } from "../Pager";
import { Fold } from "../reconcile/Fold";
import { TypedEntry } from "./FileDetails";
import { FileLine } from "./FileLine";
import { fileRows, KINDS, shownName, STATUSES, type FileRow, type FilesReport, type FileStatus } from "./fileRows";
import { useImportActions } from "./useImportActions";
import "./filesTable.css";

const PAGE_SIZE = 15;
const TYPED_SIZE = 10;
const HEADINGS = ["File", "Person", "Type", "Period", "Added", "Status", "Actions"];
const NOBODY = "—";

/** What an undo did, kept in view until it is read. */
const UndoDone: React.FC<{ s: InboxImportState; privacy: boolean }> = ({ s, privacy }) => {
  const done = s.undoResult;
  const box = useRef<HTMLDivElement>(null);
  // The row was far down the list, and has moved.
  useEffect(() => {
    if (done) box.current?.focus();
  }, [done]);
  if (!done) return null;
  return (
    <div role="status" ref={box} tabIndex={-1}>
      <Callout tone="warning">
        <div className="space-y-2">
          <p className="font-semibold">
            The import was undone: {count(done.reversed_events, "event")} reversed, {count(done.restored_events, "event")} restored.
          </p>
          <p className="text-ink-muted">
            Undo reverses only the import&apos;s ledger rows. People, accounts and instruments created by the import stay.
          </p>
          {done.decisions.length > 0 ? (
            <>
              <p className="font-semibold">
                {done.decisions.length === 1
                  ? "One thing was decided for you, because nobody was asked about it:"
                  : `${done.decisions.length} things were decided for you, because nobody was asked about them:`}
              </p>
              <ul className="space-y-2">
                {done.decisions.map((d, i) => (
                  <li key={`${d.import_file_id}-${i}`} className="break-words">
                    {screenText(d.what_was_done, privacy)}{" "}
                    <span className="text-ink-muted">{screenText(d.if_wrong, privacy)}</span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="text-ink-muted">No other decisions were needed.</p>
          )}
          <Button size="sm" onClick={() => s.setUndoResult(null)}>Dismiss</Button>
        </div>
      </Callout>
    </div>
  );
};

/** The files of each status as one bar, and its key, which also chooses a status. */
const StatusBar: React.FC<{ files: FileRow[]; chosen: FileStatus | ""; onChoose: (status: FileStatus | "") => void }> = ({
  files, chosen, onChoose,
}) => {
  const parts = STATUSES.map((s) => ({ ...s, files: files.filter((f) => f.status === s.id).length })).filter(
    (s) => s.files > 0 || s.id === chosen
  );
  return (
    <div className="space-y-2">
      <div aria-hidden className="flex h-4 gap-0.5 overflow-hidden rounded-full bg-surface-sunken">
        {parts.map((s) => s.files > 0 && (
          <div
            key={s.id}
            className={cx("h-full min-w-1.5", s.bar, chosen && chosen !== s.id && "opacity-30")}
            style={{ flexGrow: s.files, flexBasis: 0 }}
          />
        ))}
      </div>
      <div role="group" aria-label="Show files by status" className="flex flex-wrap gap-1.5">
        {parts.map((s) => (
          <Button key={s.id} size="sm" aria-pressed={chosen === s.id} onClick={() => onChoose(chosen === s.id ? "" : s.id)}>
            <span aria-hidden className={cx("size-2.5 shrink-0 rounded-full", s.bar)} />
            {s.label} <span className="font-semibold tabular-nums">{s.files.toLocaleString("en-IN")}</span>
          </Button>
        ))}
      </div>
    </div>
  );
};

/**
 * Every imported file once: whether your data still says what it says, and undoing its import or
 * reading it again. Stands in for the Inbox's History, and has the files check beside it.
 */
export const ImportedFiles: React.FC<
  Pick<InboxPageProps, "imports" | "privacy" | "onEditsLostByReverse" | "onReverseImport"> & {
    s: InboxImportState;
    /** Only this person's files; undefined for the family. */
    ownerLabel?: string;
    /** Opens Import, where a file read again waits. */
    onShowImport: () => void;
  }
> = ({ s, imports, privacy, ownerLabel, onEditsLostByReverse, onReverseImport, onShowImport }) => {
  // A changed list of imports loads the files again.
  const { data: report, failed, retry } = useLoaded<FilesReport>("/api/source-files", imports);
  const actions = useImportActions({ s, onEditsLostByReverse, onReverseImport, onReadAgain: onShowImport });
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [person, setPerson] = useState("");
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState<FileStatus | "">("");
  const [page, setPage] = useState({ of: "", offset: 0 });
  const [typedOffset, setTypedOffset] = useState(0);
  const check = async () => {
    setChecking(true);
    setError(null);
    try {
      await apiJson<FilesReport>("/api/source-files/verify", { method: "POST" });
      retry();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setChecking(false);
    }
  };
  if (!report && !failed) return <Card className="h-64 animate-pulse" aria-busy="true" />;

  const all = fileRows(report, imports);
  // A file can hold several people's rows.
  const mine = ownerLabel ? all.filter((f) => f.people.includes(ownerLabel)) : all;
  const nobodys = ownerLabel ? all.filter((f) => f.people.length === 0).length : 0;
  const people = [...new Set(mine.flatMap((f) => (f.people.length > 0 ? f.people : [NOBODY])))].sort();
  const kinds = (Object.keys(KINDS) as FileRow["kind"][]).filter((k) => mine.some((f) => f.kind === k));
  const chosenPerson = !ownerLabel && people.includes(person) ? person : "";
  const wanted = text.trim().toLowerCase();
  const found = mine.filter(
    (f) =>
      (!wanted || shownName(f, privacy).toLowerCase().includes(wanted)) &&
      (!kind || f.kind === kind) &&
      (!chosenPerson || (chosenPerson === NOBODY ? f.people.length === 0 : f.people.includes(chosenPerson)))
  );
  const shown = status ? found.filter((f) => f.status === status) : found;
  const filters = JSON.stringify([ownerLabel, wanted, chosenPerson, kind, status]);
  const offset = page.of === filters && page.offset < shown.length ? page.offset : 0;
  const typed = (report?.typed_by_hand ?? []).filter((t) => !ownerLabel || t.owner.split(", ").includes(ownerLabel));
  const typedAt = typedOffset < typed.length ? typedOffset : 0;
  const counted = found.filter((f) => f.status !== "undone");
  const verified = counted.filter((f) => f.status === "verified").length;

  return (
    <div className="space-y-4">
      <UndoDone s={s} privacy={privacy} />
      {failed && <LoadError title="The check of your files couldn't be loaded" message={failed} onRetry={retry} />}
      {error && <Callout tone="error">{error}</Callout>}
      {report?.changed_since && (
        <Callout tone="warning">Your data has changed since this check. Check again for the current state.</Callout>
      )}
      {report && !report.keeps_originals && (
        <Callout tone="warning">
          Keeping original files is turned off in Settings → Original statements, so new files can&apos;t be checked
          later.
        </Callout>
      )}
      {all.length === 0 && !failed ? (
        <EmptyState title="No files yet" action={<FilesLink />}>
          Every file you import is listed here, with what it added and whether your data still matches it.
        </EmptyState>
      ) : (
        <>
          <Card as="section" aria-label="At a glance" className="space-y-3 p-3 sm:p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div role="status">
                <div className="text-lg font-semibold">
                  {report?.checked_at ? `${verified.toLocaleString("en-IN")} of ${count(counted.length, "file")} verified` : count(found.length, "file")}
                  {ownerLabel && ` for ${ownerLabel}`}
                </div>
                <div className="text-sm text-ink-muted">
                  {report?.checked_at
                    ? `Last checked ${formatIstTimeOrDay(report.checked_at)}`
                    : "Not checked yet. A check reads every file again and compares it with your data. It changes nothing and can take a minute."}
                </div>
              </div>
              <Button variant="primary" loading={checking} onClick={() => void check()}>Check all files</Button>
            </div>
            <StatusBar files={found} chosen={status} onChoose={setStatus} />
          </Card>
          <div className="flex flex-wrap items-center gap-2">
            <div className="min-w-0 flex-1 basis-52">
              <Input
                type="search"
                aria-label="Search by file name"
                placeholder="Search by file name"
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
            </div>
            {!ownerLabel && people.length > 1 && (
              <Select
                label="Person"
                className="w-auto! max-w-full"
                value={chosenPerson}
                onValueChange={setPerson}
                options={[{ value: "", label: "Everyone" }, ...people.map((p) => ({ value: p, label: p === NOBODY ? "Person not known" : p }))]}
              />
            )}
            {kinds.length > 1 && (
              <Select
                label="Type"
                className="w-auto! max-w-full"
                value={kind}
                onValueChange={setKind}
                options={[{ value: "", label: "All types" }, ...kinds.map((k) => ({ value: k, label: KINDS[k] }))]}
              />
            )}
          </div>
          <Card className="v2-files overflow-hidden">
            {shown.length === 0 ? (
              <p className="p-5 text-ink-muted">
                {mine.length === 0 ? `No file is known to be ${ownerLabel}'s.` : "No file fits these filters."}
              </p>
            ) : (
              <div role="table" aria-label="Files" aria-rowcount={shown.length + 1}>
                <div role="rowgroup">
                  <div role="row" className="v2-file-row v2-file-head text-xs text-ink-muted">
                    {HEADINGS.map((h) => <span key={h} role="columnheader" className={h === "Actions" ? "text-right" : h === "File" ? "pl-5.5" : undefined}>{h}</span>)}
                  </div>
                </div>
                {shown.slice(offset, offset + PAGE_SIZE).map((f) => (
                  <FileLine key={f.key} file={f} everChecked={Boolean(report?.checked_at)} actions={actions} privacy={privacy} />
                ))}
              </div>
            )}
            {shown.length > PAGE_SIZE && (
              <div className="border-t border-rule px-3 py-2 sm:px-4">
                <Pager label="Pages of files" offset={offset} size={PAGE_SIZE} total={shown.length} onOffset={(to) => setPage({ of: filters, offset: to })} />
              </div>
            )}
          </Card>
          {nobodys > 0 && (
            <p className="text-sm text-ink-muted">
              {count(nobodys, "file")} {nobodys === 1 ? "doesn't" : "don't"} say whose {nobodys === 1 ? "it is" : "they are"}. Choose the family to see {nobodys === 1 ? "it" : "them"}.
            </p>
          )}
        </>
      )}
      {typed.length > 0 && (
        <Card>
          <Fold title="Typed by hand" detail="No file backs these, so check them yourself" end={typed.length}>
            <ul className="text-sm">
              {typed.slice(typedAt, typedAt + TYPED_SIZE).map((t, i) => (
                <TypedEntry key={typedAt + i} entry={t} privacy={privacy} />
              ))}
            </ul>
            {typed.length > TYPED_SIZE && (
              <div className="border-t border-rule px-3 py-2 sm:px-4">
                <Pager label="Pages of entries typed by hand" offset={typedAt} size={TYPED_SIZE} total={typed.length} onOffset={setTypedOffset} />
              </div>
            )}
          </Fold>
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
