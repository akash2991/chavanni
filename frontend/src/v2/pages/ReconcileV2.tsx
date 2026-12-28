import React from "react";
import { Tabs } from "../../components/ui";
import { BankMatches } from "../components/reconcile/BankMatches";
import { SourceFiles } from "../components/reconcile/SourceFiles";

export type ReconcileView = "bank" | "units" | "files";

const ABOUT: Record<ReconcileView, string> = {
  bank: "Every investment against the money that left or reached your bank.",
  units: "Units on your fund and demat statements against your transactions.",
  files: "Your data against the files you imported.",
};

/** Do your records agree with your bank, your providers' statements and your own files? */
export const ReconcileV2: React.FC<{
  view: ReconcileView;
  onView: (view: ReconcileView) => void;
  /** Statements whose units differ from the ledger, or undefined before they load. */
  unitMismatches?: number;
  /** The check of statement units: our screen or upstream's. */
  units: React.ReactNode;
  privacy: boolean;
  /** The person or HUF chosen in the sidebar, or "" for the family. */
  owner: string;
  ownerLabel?: string;
}> = ({ view, onView, unitMismatches, units, privacy, owner, ownerLabel }) => (
  <div className="space-y-4">
    <div>
      <h1 className="text-xl font-semibold tracking-tight">Reconcile</h1>
      <p className="text-sm text-ink-muted">{ABOUT[view]}</p>
    </div>
    <Tabs<ReconcileView>
      label="Reconcile views"
      value={view}
      onValueChange={onView}
      items={[
        { value: "bank", label: "Bank and investments" },
        { value: "units", label: "Units", count: unitMismatches || undefined },
        { value: "files", label: "Source files" },
      ]}
    />
    {view === "bank" ? (
      <BankMatches key={owner} owner={owner} privacy={privacy} />
    ) : view === "units" ? (
      units
    ) : (
      <SourceFiles ownerLabel={ownerLabel} privacy={privacy} />
    )}
  </div>
);
