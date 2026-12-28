import React from "react";
import { App } from "../App";
import { Button } from "../components/ui";
import { showOurScreens } from "./choice";

/** Upstream's app exactly as it ships, under a line that leads back to ours. */
export const OriginalApp: React.FC = () => (
  <>
    {/* Gone while a panel is open: the panel starts where the page's own top bar ends. */}
    <aside
      aria-label="Original screens"
      className="flex flex-wrap items-center justify-between gap-x-4 border-b border-rule bg-surface px-4 py-1 text-sm text-ink-muted [body:has(.cv-panel-slide)_&]:hidden!"
    >
      <span>
        Original screens. Net worth includes bank accounts, which returns leave out, and cash at US brokers, less loans.
        Monthly cashflows leave out trades made there.
      </span>
      <Button variant="link" size="sm" onClick={showOurScreens}>
        Show new screens
      </Button>
    </aside>
    <App />
  </>
);
