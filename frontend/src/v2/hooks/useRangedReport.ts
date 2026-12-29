import { useState } from "react";
import type { ScopedReport } from "./useLoaded";
import { useLoaded } from "./useLoaded";
import { usePanelRange } from "./usePanelRange";

export interface RangeChoice {
  period: string;
  setPeriod: (period: string) => void;
}

export interface RangedReport<T> extends ScopedReport<T>, RangeChoice {
  /** On the way: `data` is null, or still what the range chosen before showed. */
  loading: boolean;
}

/**
 * A panel's own report, for the date range chosen on that panel. `url` has the person and filter.
 * Another range loads over the last one's figures, whose dates are on the panel; another person's
 * figures never stay. A null `url` loads nothing.
 */
export function useRangedReport<T>(panel: string, url: string | null, token: unknown, first?: string): RangedReport<T> {
  const [period, setPeriod] = usePanelRange(panel, first);
  const { data, failed, retry } = useLoaded<T>(
    url === null ? null : `${url}${url.includes("?") ? "&" : "?"}period=${period}`,
    token
  );
  const [last, setLast] = useState<{ url: string | null; data: T } | null>(null);
  if (data !== null && data !== last?.data) setLast({ url, data });
  const kept = failed === null && last?.url === url ? last.data : null;
  return { data: data ?? kept, failed, retry, loading: data === null && failed === null, period, setPeriod };
}
