import React from "react";
import type { components } from "../../api/schema";
import { SegmentedControl } from "../../components/ui";
import { formatDayMonth } from "../../lib/istDate";
import { PERIODS } from "../../lib/overview";
import type { RangeChoice } from "../hooks/useRangedReport";

export type DateRange = components["schemas"]["RangeDto"];

const ITEMS = PERIODS.map((p) => ({ value: p, label: p }));

/** The one date range control: in the header of every panel that shows money over time. */
export const PanelRange: React.FC<{ of: string; range: RangeChoice; className?: string }> = ({
  of,
  range,
  className,
}) => (
  <SegmentedControl
    label={`Date range: ${of}`}
    size="sm"
    className={className}
    value={range.period}
    onValueChange={range.setPeriod}
    items={ITEMS}
  />
);

/** Always with the year: a range often ends a year after it starts. */
const fullDay = (day: string) => {
  const text = formatDayMonth(day);
  return /\d{4}$/.test(text) ? text : `${text} ${day.slice(0, 4)}`;
};

/** "28 Dec 2025 to 28 Dec 2026", and from when there is anything to show if that is later. */
export function rangeText(range: DateRange | null | undefined): string {
  if (!range) return "";
  const { start, end, data_from: from } = range;
  if (start === null) return from === null ? "" : `${fullDay(from)} to ${fullDay(end)}`;
  const days = `${fullDay(start)} to ${fullDay(end)}`;
  return from !== null && from > start ? `${days} · data starts ${fullDay(from)}` : days;
}
