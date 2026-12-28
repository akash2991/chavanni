import React, { useRef, useState } from "react";
import type { components } from "../../../api/schema";
import { apiJson } from "../../../lib/api";
import { formatDayMonth } from "../../../lib/istDate";
import { Badge, Button, Callout, Card, Select } from "../../../components/ui";
import { Upload } from "../../../components/ui/icons";
import { errorText, postJson, Rupees } from "../../../components/bank/bankShared";
import { digitsHidden, HIDDEN, type BankOverview } from "./bankText";

type Preview = components["schemas"]["BankImportPreviewResponse"];
type PreviewFile = Preview["files"][number];
type Committed = components["schemas"]["BankImportCommitResponse"];

const FileCard: React.FC<{
  file: PreviewFile;
  people: BankOverview["owners"];
  owner: string;
  onOwner: (owner: string) => void;
  privacy: boolean;
}> = ({ file, people, owner, onOwner, privacy }) => (
  <li className="space-y-1.5 border-t border-rule px-4 py-3 text-sm first:border-t-0">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="min-w-0 font-semibold break-words [overflow-wrap:anywhere]">{privacy ? HIDDEN : file.file_name}</span>
      <Badge tone={file.token ? "gain" : "loss"}>{file.token ? "Checks passed" : "Can't import"}</Badge>
    </div>
    {file.period_from && file.period_to && (
      <div className="text-ink-muted">
        {file.kind === "broker" ? `${file.bank} funds statement` : `${digitsHidden(`${file.bank} ••${file.last4}`, privacy)}, ${file.owner_label}`}{" "}
        · {formatDayMonth(file.period_from)} to {formatDayMonth(file.period_to)}
      </div>
    )}
    {file.token && (
      <div className="text-ink-muted">
        {file.row_count} {file.kind === "broker" ? "transfers" : "transactions"}
        {file.kind === "bank" && `: ${file.new_count} new, ${file.already_saved} already saved`} · In{" "}
        <Rupees value={file.money_in ?? null} privacy={privacy} /> · Out{" "}
        <Rupees value={file.money_out ?? null} privacy={privacy} /> · Closing{" "}
        <Rupees value={file.closing ?? null} privacy={privacy} />
      </div>
    )}
    {file.needs_owner && (
      <Select
        label={`Whose broker account is ${privacy ? "this" : file.file_name}`}
        placeholder="Whose account is this?"
        value={owner}
        onValueChange={onOwner}
        options={people.map((p) => ({ value: p.id, label: p.label }))}
      />
    )}
    {/* Notes and problems quote the file's rows. */}
    {(file.notes ?? []).map((note) => (
      <p key={note} className="text-ink-muted">
        {privacy ? HIDDEN : note}
      </p>
    ))}
    {(file.problems ?? []).length > 0 && (
      <ul className="list-disc pl-5 text-loss">
        {(file.problems ?? []).map((problem) => (
          <li key={problem}>{privacy ? HIDDEN : problem}</li>
        ))}
      </ul>
    )}
  </li>
);

/** Add statements, see what was read and checked, then save. */
export const ImportStatements: React.FC<{
  data: BankOverview;
  privacy: boolean;
  onImported: () => void;
}> = ({ data, privacy, onImported }) => {
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<PreviewFile[]>([]);
  const [owners, setOwners] = useState<Record<string, string>>({});
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState<"reading" | "saving" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<Committed | null>(null);
  const people = data.owners.filter((o) => o.kind === "person");

  const read = async (chosen: File[]) => {
    if (chosen.length === 0) return;
    setBusy("reading");
    setError(null);
    setDone(null);
    const form = new FormData();
    chosen.forEach((f) => form.append("files", f));
    try {
      const preview = await apiJson<Preview>("/api/bank/import/preview", { method: "POST", body: form });
      setFiles(preview.files);
      setOwners({});
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  };
  const ready = files.filter((f) => f.token);
  const missingOwner = ready.some((f) => f.needs_owner && !owners[f.token!]);
  const save = async () => {
    setBusy("saving");
    setError(null);
    try {
      const result = await postJson<Committed>("/api/bank/import/commit", {
        files: ready.map((f) => ({ token: f.token, owner_id: owners[f.token!] ?? null })),
      });
      setDone(result);
      setFiles([]);
      onImported();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="space-y-4">
      <Card
        className={`flex flex-col items-center gap-3 border-dashed p-6 text-center ${dragging ? "border-accent" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          void read([...e.dataTransfer.files]);
        }}
      >
        <p className="max-w-xl text-ink-muted">
          Drop bank statements here: Excel or CSV files from HDFC Bank, SBI, Axis Bank or ICICI Bank,
          or a Zerodha equity funds statement. You see the checks before anything is saved.
        </p>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          aria-label="Bank statement files"
          accept=".xlsx,.xls,.csv,.txt"
          onChange={(e) => {
            void read([...(e.target.files ?? [])]);
            e.target.value = "";
          }}
        />
        <Button
          variant={ready.length > 0 ? "secondary" : "primary"}
          icon={<Upload aria-hidden />}
          loading={busy === "reading"}
          disabled={busy !== null}
          onClick={() => input.current?.click()}
        >
          Choose files
        </Button>
      </Card>
      {error && <Callout tone="error">{error}</Callout>}
      {done && (
        <Callout tone={done.problems.length > 0 ? "warning" : "success"} role="status" title="Import finished">
          {done.added} added, {done.already_saved} already saved.
          {done.problems.map((p) => (
            <div key={p}>{privacy ? HIDDEN : p}</div>
          ))}
        </Callout>
      )}
      {files.length > 0 && (
        <Card as="section">
          <ul>
            {files.map((file, i) => (
              <FileCard
                key={file.token ?? `${file.file_name}-${i}`}
                file={file}
                people={people}
                owner={file.token ? owners[file.token] ?? "" : ""}
                onOwner={(owner) => setOwners((now) => ({ ...now, [file.token!]: owner }))}
                privacy={privacy}
              />
            ))}
          </ul>
          <div className="flex justify-end gap-2 border-t border-rule px-4 py-3">
            <Button disabled={busy !== null} onClick={() => setFiles([])}>
              Cancel
            </Button>
            <Button
              variant="primary"
              loading={busy === "saving"}
              disabled={ready.length === 0 || missingOwner || busy !== null}
              onClick={() => void save()}
            >
              Save {ready.length} {ready.length === 1 ? "file" : "files"}
            </Button>
          </div>
        </Card>
      )}
    </div>
  );
};
