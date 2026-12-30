import React, { useContext } from "react";
import type { components } from "../../api/schema";
import { rateLink } from "../../lib/holdingsPanel";
import { Button } from "../ui";
import { QualityUiContext } from "./QualityBadge";

/** The way to the exchange rate a row is waiting on; nothing when it waits on none.
 *
 * A row without a quality note gives the `date` of its missing US dollar rate instead. */
export const EnterRateButton: React.FC<{
  quality?: components["schemas"]["QualityDto"] | null;
  date?: string;
  "aria-label"?: string;
  variant?: "link" | "secondary";
}> = ({ quality, date, variant = "link", "aria-label": ariaLabel }) => {
  const ui = useContext(QualityUiContext);
  const link = date
    ? { path: `/settings?tab=system&fx_date=${date}`, label: "Enter exchange rate" }
    : rateLink(quality);
  if (!link) return null;
  return (
    <Button
      variant={variant}
      size="sm"
      aria-label={ariaLabel}
      className={variant === "link" ? "max-w-24 text-right leading-tight" : undefined}
      onClick={() => ui.navigate?.(link.path)}
    >
      {/* Wraps, so a narrow table column isn't pushed into breaking the badge beside it mid-word.
          In its own element, as some themes cut plain button text to one line. */}
      <span className={variant === "link" ? "whitespace-normal" : undefined}>{link.label}</span>
    </Button>
  );
};
