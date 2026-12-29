import React, { useState } from "react";
import type { components } from "../../api/schema";
import { ImportStatements } from "../components/bank/ImportStatements";
import type { BankOverview } from "../components/bank/bankText";
import { Exports, type ExportsProps } from "../components/Exports";
import { LoadError } from "../components/LoadError";
import { KeepsCurrency } from "../components/money/CurrencySwitch";
import NpsPanel from "../adapted/components/nps/NpsPanel";
import { Button, Callout, Card, Tabs } from "../../components/ui";
import { Plus } from "../../components/ui/icons";
import { useLoaded } from "../hooks/useLoaded";
import type { FilesTab } from "../lib/filesPage";

export interface FilesPageProps extends Omit<ExportsProps, "pans"> {
  pans: components["schemas"]["PanDto"][];
  tab: FilesTab;
  onTab: (tab: FilesTab) => void;
  /** Opens the form for one transaction or asset. */
  onAddManual: () => void;
  /** What that form saved. */
  notice: string | null;
  onDataChanged: () => Promise<void>;
  /** Bank statements were saved, perhaps for an account holder not seen before. */
  onBankImported: () => void;
}

const BankImport: React.FC<{ privacy: boolean; onImported: () => void }> = ({ privacy, onImported }) => {
  const [saves, setSaves] = useState(0);
  const { data, failed, retry } = useLoaded<BankOverview>("/api/bank/overview?period=latest", saves);
  // The files being checked stay on screen while the list of people loads again after a save.
  const [last, setLast] = useState<BankOverview | null>(null);
  if (data && data !== last) setLast(data);
  if (failed) return <LoadError title="The list of people couldn't be loaded" message={failed} onRetry={retry} />;
  const shown = data ?? last;
  if (!shown) return <Card className="h-40 animate-pulse" aria-busy="true" />;
  return (
    <ImportStatements
      data={shown}
      privacy={privacy}
      onImported={() => {
        setSaves((n) => n + 1);
        onImported();
      }}
    />
  );
};

/** Everything that goes into Chavanni or comes out of it. The import of investment files, and the list of all files, are drawn below it. */
export const FilesPage: React.FC<FilesPageProps> = ({
  tab, onTab, onAddManual, notice, onDataChanged, onBankImported, ...exports
}) => (
  <div className="mb-4 space-y-4">
    <h1 className="text-xl font-semibold tracking-tight">Import &amp; export</h1>
    <Tabs<FilesTab>
      label="Import and export"
      value={tab}
      onValueChange={onTab}
      items={[
        { value: "import", label: "Investments & EPF" },
        { value: "bank", label: "Bank & tax papers" },
        { value: "add", label: "Add by hand" },
        { value: "export", label: "Export" },
        { value: "files", label: "Files" },
      ]}
    />
    {tab === "bank" && (
      <KeepsCurrency note="Bank amounts are always in rupees.">
        <div className="space-y-4">
          <BankImport privacy={exports.privacy} onImported={onBankImported} />
          <Card as="section" className="space-y-1 p-4 text-sm">
            <h2 className="text-md font-semibold">Tax papers</h2>
            <p className="text-ink-muted">
              Form 26AS, AIS, TIS, ITR acknowledgments and tax computations are read from a folder on the
              computer Chavanni runs on: <code>chavanni tax-documents import FOLDER</code>. Add{" "}
              <code>--apply</code> to save them. They then show in Tax → Tax returns.
            </p>
          </Card>
        </div>
      </KeepsCurrency>
    )}
    {tab === "add" && (
      <>
        {notice && (
          <div role="status">
            <Callout tone="success">{notice}</Callout>
          </div>
        )}
        <Card as="section" className="flex flex-wrap items-center justify-between gap-3 p-4">
          <div className="min-w-0 flex-1 basis-60">
            <h2 className="text-md font-semibold">A transaction or an asset</h2>
            <p className="text-sm text-ink-muted">
              A buy, sale, dividend, deposit, EPF or PPF entry, or something no statement covers, such as
              property.
            </p>
          </div>
          <Button variant="primary" icon={<Plus />} onClick={onAddManual}>
            Add transaction / asset
          </Button>
        </Card>
        <NpsPanel part="entry" privacy={exports.privacy} selectedPan={exports.selectedPan} onChanged={onDataChanged} />
      </>
    )}
    {tab === "export" && <Exports {...exports} />}
  </div>
);
