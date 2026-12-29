import type { components } from "../../../api/schema";
import type { ImportFileDto } from "../../../lib/inbox";
import { maskPanText } from "../../../lib/pan";
import { sourceKindLabel } from "../../../lib/sourceLabels";
import type { Tone } from "../../../components/ui/Badge";
import { digitsHidden, HIDDEN } from "../bank/bankText";

export type FilesReport = components["schemas"]["SourceFilesResponse"];
export type CheckedFile = FilesReport["files"][number];
type SavedFile = FilesReport["saved"][number];

/** One file, with what the last check found in it and, for an investment file, its import. */
export interface FileRow {
  key: string;
  kind: SavedFile["kind"];
  fileId: string | null;
  name: string;
  people: string[];
  source: string;
  addedAt: string | null;
  from: string | null;
  to: string | null;
  status: FileStatus;
  check: CheckedFile | null;
  imported: ImportFileDto | null;
}

export type FileStatus = CheckedFile["status"] | "not_checked" | "undone";

/** What needs a person comes first. */
export const STATUSES: ReadonlyArray<{ id: FileStatus; label: string; tone: Tone; bar: string }> = [
  { id: "differs", label: "Differs", tone: "loss", bar: "bg-loss" },
  { id: "original_changed", label: "Original changed", tone: "loss", bar: "bg-error" },
  { id: "original_missing", label: "Original missing", tone: "warning", bar: "bg-warning" },
  { id: "unreadable", label: "Can't be re-read", tone: "warning", bar: "bg-highlight" },
  { id: "not_checked", label: "Not checked yet", tone: "neutral", bar: "bg-accent" },
  { id: "not_rechecked", label: "Not re-checked", tone: "neutral", bar: "bg-ink-muted" },
  { id: "verified", label: "Verified", tone: "gain", bar: "bg-gain" },
  { id: "undone", label: "Undone", tone: "neutral", bar: "bg-rule-strong" },
];
const PLACE = new Map(STATUSES.map((s, i) => [s.id, i]));

export const KINDS: Record<FileRow["kind"], string> = {
  ledger: "Investments", bank: "Bank", broker: "Broker funds", deposits: "US deposits", tax: "Tax papers", insurance: "Insurance",
};

const people = (owner: string) => (owner ? owner.split(", ") : []);

function statusOf(kind: FileRow["kind"], check: CheckedFile | null, imported: ImportFileDto | null): FileStatus {
  if (imported && imported.status !== "committed") return "undone";
  if (check) return check.status;
  // The check has no reader for these two.
  return kind === "tax" || kind === "insurance" ? "not_rechecked" : "not_checked";
}

/** Every file once: those there are now, with the last check and the list of imports beside them. */
export function fileRows(report: FilesReport | null, imports: ImportFileDto[]): FileRow[] {
  const importsById = new Map(imports.map((i) => [`import-${i.id}`, i]));
  // A check from before ids were kept, or of saved deposits that can't be read, has only a name.
  const named = (f: { kind: string; file_name: string; imported_at: string | null }) =>
    `${f.kind}|${f.file_name}|${f.imported_at}`;
  const checks = new Map((report?.files ?? []).map((c) => [c.file_id ?? named(c), c]));
  const row = (f: Omit<FileRow, "status" | "imported">): FileRow => {
    const imported = importsById.get(f.fileId ?? "") ?? null;
    return { ...f, imported, status: statusOf(f.kind, f.check, imported) };
  };
  const rows = (report?.saved ?? []).map((f) => {
    const last = checks.get(f.file_id) ?? checks.get(named(f));
    // The same file imported again since then hasn't been checked.
    const check = last && last.imported_at === f.imported_at ? last : null;
    return row({
      key: f.file_id, kind: f.kind, fileId: f.file_id, name: f.file_name, people: people(check?.owner || f.owner),
      source: f.source, addedAt: f.imported_at, from: check?.period_from ?? f.period_from,
      to: check?.period_to ?? f.period_to, check,
    });
  });
  const known = new Set(rows.map((r) => r.fileId));
  const listed = new Set((report?.saved ?? []).map(named));
  for (const [key, c] of checks) {
    if (c.file_id !== null || listed.has(key)) continue;
    rows.push(row({
      key, kind: c.kind, fileId: null, name: c.file_name, people: people(c.owner), source: c.source,
      addedAt: c.imported_at, from: c.period_from, to: c.period_to, check: c,
    }));
  }
  // The list of imports loads apart, so it can be ahead of the files, or there without them.
  for (const [id, i] of importsById) {
    if (known.has(id)) continue;
    rows.push(row({
      key: id, kind: "ledger", fileId: id, name: i.filename, people: [], source: i.source_kind,
      addedAt: i.imported_at, from: null, to: null, check: null,
    }));
  }
  return rows.sort(
    (a, b) =>
      (PLACE.get(a.status) ?? 0) - (PLACE.get(b.status) ?? 0) ||
      (b.addedAt ?? "").localeCompare(a.addedAt ?? "") || a.name.localeCompare(b.name)
  );
}

/** A policy's file name can say whose it is and with whom, so it is hidden as in Insurance. */
export const shownName = (file: FileRow, privacy: boolean) =>
  privacy && file.kind === "insurance" ? HIDDEN : maskPanText(file.name);

export const shownSource = (file: FileRow, privacy: boolean) =>
  file.kind === "ledger" ? sourceKindLabel(file.source) : digitsHidden(file.source, privacy);
