import React, { createContext, useContext, useState } from "react";
import type { components } from "../../api/schema";
import { Badge } from "../../components/ui";
import { useLoaded } from "../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";

type DataAge = components["schemas"]["DataAgeResponse"];

const SourceLines = React.lazy(() => import("./DataAgeList").then((m) => ({ default: m.SourceLines })));

const Loaded = createContext<{ data: DataAge | null; privacy: boolean }>({ data: null, privacy: true });

/** Asks once how old the data is, for every `UpdatedOn` inside. `token` changes with the data. */
export const DataAgeProvider: React.FC<{
  panId?: string;
  bucket?: string;
  token: unknown;
  privacy: boolean;
  children: React.ReactNode;
}> = ({ panId = "", bucket = "all", token, privacy, children }) => {
  const qs = new URLSearchParams({ bucket });
  if (panId) qs.set("pan_id", panId);
  const { data } = useLoaded<DataAge>(`/api/data-age?${qs}`, token);
  return <Loaded.Provider value={{ data, privacy }}>{children}</Loaded.Provider>;
};

export const daysAgo = (days: number) =>
  days === 0 ? "today" : days === 1 ? "yesterday" : `${days.toLocaleString("en-IN")} days ago`;

/** The day most of these holdings' data runs up to, and whether that is old. Null until it is known. */
export function useUsualDay(ids: readonly number[]): { day: string; old: boolean } | null {
  const { data } = useContext(Loaded);
  const counts = new Map<string, number>();
  const ages = ids.flatMap((id) => data?.holdings[String(id)] ?? []);
  for (const { up_to: day } of ages) if (day !== null) counts.set(day, (counts.get(day) ?? 0) + 1);
  const [usual] = [...counts].sort((a, b) => b[1] - a[1] || b[0].localeCompare(a[0]));
  return usual ? { day: usual[0], old: ages.some((a) => a.up_to === usual[0] && a.old) } : null;
}

/** The oldest day the data behind these holdings runs up to, in a sentence. Null until it is known. */
export function useOldestDay(ids: readonly number[]): string | null {
  const { data } = useContext(Loaded);
  const ages = ids.flatMap((id) => data?.holdings[String(id)] ?? []);
  if (ages.length === 0) return null;
  const [oldest] = ages.filter((a) => a.up_to !== null).sort((a, b) => a.up_to!.localeCompare(b.up_to!));
  const undated = ages.filter((a) => a.up_to === null || a.not_known > 0).length;
  return [
    oldest && `The oldest statement runs up to ${formatDayMonth(oldest.up_to!)}${oldest.days === null ? "" : `, ${daysAgo(oldest.days)}`}.`,
    undated > 0 && `${undated} ${undated === 1 ? "holding has" : "holdings have"} a source without a date.`,
  ].filter(Boolean).join(" ");
}

/** One holding's day, only where it isn't the one said for all of them. */
export const OtherDay: React.FC<{ id: number; usual: string | null }> = ({ id, usual }) => {
  const age = useContext(Loaded).data?.holdings[String(id)];
  if (!age || age.up_to === usual) return null;
  return (
    <>
      {" "}· Updated {age.up_to === null ? "—" : formatDayMonth(age.up_to)} {age.old && <Badge>Old</Badge>}
    </>
  );
};

interface UpdatedOnProps {
  of: "holdings" | "groups" | "investment_types" | "assets" | "people" | "bank_accounts";
  id: string | number;
  /** What it is about, for a screen reader that lists the buttons on the page. */
  subject: string;
  /** Shown until the answer is there, or if it can't be loaded. */
  fallback?: React.ReactNode;
}

/**
 * How far the data behind a figure goes: the last day its oldest statement covers, not the price
 * date. Opens to every file behind it.
 */
export const UpdatedOn: React.FC<UpdatedOnProps> = ({ of, id, subject, fallback = null }) => {
  const { data, privacy } = useContext(Loaded);
  const [open, setOpen] = useState(false);
  const age = data?.[of][String(id)];
  if (!data || !age) return <>{fallback}</>;
  return (
    // A row that opens something when clicked must not do so from here.
    <details
      className="text-xs font-normal text-ink-muted"
      onClick={(e) => e.stopPropagation()}
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary className="min-h-6 cursor-pointer py-1">
        <span>
          Updated {age.up_to === null ? "—" : formatDayMonth(age.up_to)}
          <span className="sr-only">, {subject}</span>
          {age.days !== null && ` · ${daysAgo(age.days)}`}
          {age.not_known > 0 && ` · ${age.not_known} without a date`}
        </span>{" "}
        {age.old && <Badge>Old</Badge>}
      </summary>
      {open && (
        <React.Suspense fallback={null}>
          <SourceLines sources={age.sources.map((at) => data.sources[at])} privacy={privacy} />
        </React.Suspense>
      )}
    </details>
  );
};
