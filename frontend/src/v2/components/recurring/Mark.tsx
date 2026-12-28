import React from "react";
import { InfoTip } from "../../../components/common/InfoTip";
import { Badge } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { itemName, type RecurringItem } from "./recurringText";

const TAX = "Without the 18% GST, which premiums no longer have. The bank payment still had it.";

/** What the mark says, and why; null when nothing about the item is in doubt. */
function markOf(item: RecurringItem): { text: string; why?: string } | null {
  if (item.standing === "unseen") {
    const seen = `Last seen in the bank on ${formatDayMonth(item.last_paid)}. You said it is still paid.`;
    return item.estimated ? { text: "Estimated", why: `${seen} ${TAX}` } : { text: "Not seen in bank", why: seen };
  }
  if (item.standing === "missed") {
    return { text: `Expected${item.next_expected ? ` ${formatDayMonth(item.next_expected)}` : ""}, not seen` };
  }
  if (item.standing === "no_statement") {
    return {
      text: "Statement needed",
      why: `Statements end ${item.statements_end ? formatDayMonth(item.statements_end) : "too early"}, so it can't be told if it was paid again.`,
    };
  }
  if (item.estimated === "tax_removed") return { text: "Estimated", why: TAX };
  if (item.estimated) {
    return { text: "Estimated", why: `Worked out for a year from the ${item.covered_months} months that have statements.` };
  }
  if (item.every === "irregular" && item.covered_months < 6) {
    return {
      text: "Part of a year",
      why: `Only ${item.covered_months} of 12 months have statements, too few to work out a year. It probably costs more.`,
    };
  }
  return null;
}

/** The one mark of a card. */
export const Mark: React.FC<{ item: RecurringItem; privacy: boolean }> = ({ item, privacy }) => {
  const mark = markOf(item);
  if (!mark) return null;
  return (
    <p className="flex items-center gap-1">
      <Badge tone="warning">{mark.text}</Badge>
      {mark.why && <InfoTip label={mark.text} ariaLabel={`Explain ${mark.text}: ${itemName(item, privacy)}`} explanation={mark.why} />}
    </p>
  );
};
