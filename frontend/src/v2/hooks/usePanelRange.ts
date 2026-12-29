import { useState } from "react";
import { PERIODS } from "../../lib/overview";

const FIRST = "1Y";
const keyOf = (panel: string) => `chavanni_range_${panel}`;

function savedPeriod(panel: string, first: string): string {
  try {
    const saved = localStorage.getItem(keyOf(panel));
    return saved !== null && PERIODS.includes(saved) ? saved : first;
  } catch {
    return first;
  }
}

/** The date range chosen for one panel, remembered on this device. `first` is what it starts with. */
export function usePanelRange(panel: string, first = FIRST): [string, (period: string) => void] {
  const [period, setPeriod] = useState(() => savedPeriod(panel, first));
  const choose = (next: string) => {
    setPeriod(next);
    try {
      localStorage.setItem(keyOf(panel), next);
    } catch {
      // Storage is full or blocked: the choice lasts until the page closes.
    }
  };
  return [period, choose];
}
