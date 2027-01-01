import React from "react";
import { BankMatches } from "../components/reconcile/BankMatches";

export type ReconcileView = "bank" | "units";

/** Do your records agree with your bank and your providers' statements? */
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
}> = ({ view, onView, unitMismatches, units, privacy, owner }) => (
  <div className="space-y-4">
    {/* The tab above names the page, so its title is for screen readers only. */}
    <div className="sr-only">
      <h1>Reconcile</h1>
      <p>Your records against your bank and your providers&apos; statements.</p>
    </div>
    <BankMatches key={owner} owner={owner} privacy={privacy} view={view} onView={onView} units={units} unitMismatches={unitMismatches} />
  </div>
);
