import React from "react";
import type { HoldingsPageProps } from "../../pages/HoldingsPage";

/** What upstream's Holdings can't say about rows our server adds. */
export const OriginalHoldingsNotes: React.FC<HoldingsPageProps> = ({ holdings }) =>
  holdings.some((h) => h.us_wallet) ? (
    <p role="note" className="mb-4 text-sm text-ink-muted">
      Cash at US brokers is listed as 1 unit. It has no cost, so invested and gain leave it out.
    </p>
  ) : null;
