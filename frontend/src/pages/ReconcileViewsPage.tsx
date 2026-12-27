import React from "react";
import { InvestmentPayments } from "../components/reconcile/InvestmentPayments";
import { SourceFiles } from "../components/reconcile/SourceFiles";
import { Tabs } from "../components/ui";

export type ReconcileView = "bank" | "units" | "files";

export interface ReconcileViewsPageProps {
  view: ReconcileView;
  onView: (view: ReconcileView) => void;
  /** Statements whose units differ from the ledger, or undefined before they load. */
  unitMismatches?: number;
  /** The check of statement units against the ledger. */
  units: React.ReactNode;
  privacy: boolean;
  /** The person or HUF chosen in the header, or "" for the family. */
  owner: string;
  ownerLabel?: string;
  onImportStatements: () => void;
}

const ABOUT: Record<ReconcileView, string> = {
  bank: "Every investment and withdrawal against the money that left or reached your bank, both ways.",
  units: "Whether the units on your fund and demat statements equal the units your transactions add up to.",
  files: "Whether your data still says exactly what the files you imported say.",
};

/** Do your records agree with your bank, and with your providers' statements? */
export const ReconcileViewsPage: React.FC<ReconcileViewsPageProps> = ({
  view,
  onView,
  unitMismatches,
  units,
  privacy,
  owner,
  ownerLabel,
  onImportStatements,
}) => (
  <div className="space-y-4">
    <div>
      <h1 className="text-xl font-semibold tracking-tight">Reconcile</h1>
      <p className="text-base text-ink-muted">
        {ABOUT[view]}
      </p>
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
      <InvestmentPayments
        owner={owner}
        privacy={privacy}
        onImportStatements={onImportStatements}
      />
    ) : view === "units" ? (
      units
    ) : (
      <SourceFiles ownerLabel={ownerLabel} privacy={privacy} onImportStatements={onImportStatements} />
    )}
  </div>
);
