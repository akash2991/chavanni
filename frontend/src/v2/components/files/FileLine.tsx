import React, { useState } from "react";
import { Badge, Button, Callout, cx, IconButton, Input } from "../../../components/ui";
import { ChevronDown, RefreshCw, Undo2 } from "../../../components/ui/icons";
import { formatDayMonth, formatIstDate } from "../../../lib/istDate";
import { screenText } from "../../../lib/privacy";
import { count, dayRange } from "../bank/bankText";
import { OriginalFileButton } from "../sources/OriginalFile";
import { FileDetails } from "./FileDetails";
import { shownName, shownSource, STATUSES, type FileRow } from "./fileRows";
import type { ImportActions } from "./useImportActions";

/** One fact of a file: under its heading in the table, or after a word of its own on a narrow page. */
const FactCell: React.FC<{ word?: string; missing: string; children: React.ReactNode }> = ({ word, missing, children }) => (
  <span role="cell" className="min-w-0 text-sm text-ink-muted wrap-anywhere">
    {word && <span className="v2-file-word">{word} </span>}
    {children || <span title={missing}>—<span className="sr-only"> {missing}</span></span>}
  </span>
);

/** What must be answered before an import is undone or read again. */
const Question: React.FC<{ name: string; importId: number; actions: ImportActions; privacy: boolean }> = ({
  name, importId, actions, privacy,
}) => {
  const [password, setPassword] = useState("");
  const { asking, failed, busy } = actions;
  if (failed?.importId === importId) {
    return <Callout tone="error" className="wrap-anywhere">{failed.message}</Callout>;
  }
  if (asking?.importId !== importId) return null;
  if (asking.about === "undo") {
    return (
      <div role="alert">
        <Callout tone="warning" title={asking.lost.length > 0 ? "These changes you made by hand will be lost:" : `Undo the import of ${name}?`}>
          {asking.lost.length > 0 && (
            <ul className="list-disc space-y-0.5 pl-5">
              {asking.lost.map((edit, i) => (
                <li key={i}>{screenText(edit.message, privacy)}</li>
              ))}
            </ul>
          )}
          <div className="mt-2 flex flex-wrap gap-2">
            <Button variant="danger" size="sm" loading={busy !== null} onClick={() => void actions.undo(importId)}>Undo import</Button>
            <Button size="sm" onClick={actions.cancel}>Cancel</Button>
          </div>
        </Callout>
      </div>
    );
  }
  if (asking.about === "replace") {
    return (
      <div role="alert">
        <Callout tone="warning">
          The files you are reviewing in Import are not added yet. This file would replace them.
          <div className="mt-2 flex flex-wrap gap-2">
            <Button size="sm" loading={busy !== null} onClick={() => void actions.readAgain(importId)}>Replace them</Button>
            <Button size="sm" onClick={actions.cancel}>Cancel</Button>
          </div>
        </Callout>
      </div>
    );
  }
  return (
    <Callout tone="warning">
      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          void actions.readAgain(importId, password);
        }}
      >
        <p>This PDF is locked. Enter its password to read it again.</p>
        <div className="flex flex-wrap items-center gap-2">
          <div className="w-44">
            <Input
              type="password"
              size="sm"
              autoComplete="off"
              aria-label={`PDF password for ${name}`}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>
          <Button type="submit" variant="primary" size="sm" loading={busy !== null}>Read with password</Button>
          <Button size="sm" onClick={actions.cancel}>Cancel</Button>
        </div>
      </form>
    </Callout>
  );
};

/** A file as a row of the table, and under it what it is asked about and its details. */
export const FileLine: React.FC<{ file: FileRow; everChecked: boolean; actions: ImportActions; privacy: boolean }> = ({
  file, everChecked, actions, privacy,
}) => {
  const [open, setOpen] = useState(false);
  const { imported, check } = file;
  const name = shownName(file, privacy);
  const status = STATUSES.find((s) => s.id === file.status)!;
  const about = imported && (actions.asking?.importId === imported.id || actions.failed?.importId === imported.id);
  const differences = file.status === "undone" ? 0 : (check?.differences.length ?? 0);
  const notAdded = imported?.rows_not_added.length ?? 0;
  return (
    <div role="rowgroup" className="border-t border-rule">
      <div role="row" className="v2-file-row">
        <div role="rowheader" className="min-w-0">
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
            className="motion-colors flex w-full cursor-pointer items-start gap-2 rounded-field py-1 text-left hover:bg-surface-hover"
          >
            <ChevronDown aria-hidden className={cx("mt-1 size-3.5 shrink-0 text-ink-muted", !open && "-rotate-90")} />
            <span className="min-w-0 flex-1">
              <span className={cx("block font-semibold wrap-anywhere", file.status === "undone" && "text-ink-muted")}>{name}</span>
              {(differences > 0 || notAdded > 0) && (
                <span className="block text-xs text-ink-muted">
                  {[differences > 0 && count(differences, "difference"), notAdded > 0 && `${count(notAdded, "row")} not added`].filter(Boolean).join(" · ")}
                </span>
              )}
            </span>
          </button>
          {(imported?.auto_applied || imported?.transcribed_by_agent) && (
            <div className="flex flex-wrap gap-1.5 pl-5.5">
              {imported.auto_applied && (
                <Badge tone="gain">Auto-applied{imported.producer_label ? ` · ${imported.producer_label}` : ""}</Badge>
              )}
              {imported.transcribed_by_agent && <Badge tone="warning">Transcribed by an agent</Badge>}
            </div>
          )}
        </div>
        <FactCell missing="Not known">{file.people.join(", ")}</FactCell>
        <FactCell missing="Not known">{shownSource(file, privacy)}</FactCell>
        <FactCell missing="Not known">{file.from && file.to && dayRange(file.from, file.to)}</FactCell>
        <FactCell word="Added" missing="Not kept">{file.addedAt && formatDayMonth(formatIstDate(file.addedAt))}</FactCell>
        <span role="cell"><Badge tone={status.tone}>{status.label}</Badge></span>
        <span role="cell" className="flex justify-end gap-1">
          {imported?.status === "committed" && (
            <IconButton
              size="sm"
              label="Undo this import"
              loading={actions.busy === `undo-${imported.id}`}
              disabled={actions.busy !== null}
              onClick={() => void actions.askToUndo(imported.id)}
            >
              <Undo2 />
            </IconButton>
          )}
          {imported && (
            <IconButton
              size="sm"
              label="Read this file again"
              loading={actions.busy === `read-${imported.id}`}
              disabled={actions.busy !== null}
              onClick={() => actions.askToReadAgain(imported.id)}
            >
              <RefreshCw />
            </IconButton>
          )}
          {file.fileId && <OriginalFileButton fileId={file.fileId} compact />}
        </span>
      </div>
      {(open || about) && (
        <div role="row" className="border-t border-rule bg-surface-sunken">
          <div role="cell" aria-colspan={7} className="space-y-2 px-3 py-2.5 sm:px-4">
            {about && <Question name={name} importId={imported.id} actions={actions} privacy={privacy} />}
            {open && <FileDetails file={file} name={name} everChecked={everChecked} privacy={privacy} />}
          </div>
        </div>
      )}
    </div>
  );
};
