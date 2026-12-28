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
