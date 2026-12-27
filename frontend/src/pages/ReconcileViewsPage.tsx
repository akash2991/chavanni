import React from "react";
import { InvestmentPayments } from "../components/reconcile/InvestmentPayments";
import { Tabs } from "../components/ui";

export type ReconcileView = "bank" | "units";

export interface ReconcileViewsPageProps {
  view: ReconcileView;
  onView: (view: ReconcileView) => void;
  /** Statements whose units differ from the ledger, or undefined before they load. */
  unitMismatches?: number;
  /** The check of statement units against the ledger. */
  units: React.ReactNode;
  privacy: boolean;
  /** The person chosen in the header when the page opens. */
  initialOwner: string;
  onImportStatements: () => void;
}

/** Do your records agree with your bank, and with your providers' statements? */
export const ReconcileViewsPage: React.FC<ReconcileViewsPageProps> = ({
  view,
  onView,
  unitMismatches,
  units,
  privacy,
  initialOwner,
  onImportStatements,
}) => (
  <div className="space-y-4">
    <div>
      <h1 className="text-xl font-semibold tracking-tight">Reconcile</h1>
      <p className="text-base text-ink-muted">
        {view === "bank"
          ? "Every investment and withdrawal against the money that left or reached your bank, both ways."
          : "Whether the units on your fund and demat statements equal the units your transactions add up to."}
      </p>
    </div>
    <Tabs<ReconcileView>
      label="Reconcile views"
      value={view}
      onValueChange={onView}
      items={[
        { value: "bank", label: "Bank and investments" },
        { value: "units", label: "Units", count: unitMismatches || undefined },
      ]}
    />
    {view === "bank" ? (
      <InvestmentPayments
        initialOwner={initialOwner}
        privacy={privacy}
        onImportStatements={onImportStatements}
      />
    ) : (
      units
    )}
  </div>
);
