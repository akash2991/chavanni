import React, { useState } from "react";
import type { components } from "../../api/schema";
import { LoadError } from "../../components/common/LoadError";
import { OriginalFileButton } from "../../components/sources/OriginalFile";
import { Badge, Button, Card } from "../../components/ui";
import { useLoaded } from "../../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { digitsHidden, HIDDEN } from "./bank/bankText";
import { daysAgo } from "./UpdatedOn";

type DataAge = components["schemas"]["DataAgeResponse"];
type Source = components["schemas"]["DataSourceDto"];

const BASES: Record<string, string> = {
  file_name: "date from the file's name",
  checked: "checked with the broker's funds statement",
  given: "date you gave",
};

/** Shown at first: enough for what is oldest or has no date. */
const FIRST = 8;

const dayText = (s: Source) =>
  s.up_to === null ? "—" : `${formatDayMonth(s.up_to)}${s.days === null ? "" : ` · ${daysAgo(s.days)}`}`;

/** What the date rests on, and the file itself. */
const Origin: React.FC<{ source: Source; privacy: boolean }> = ({ source: s, privacy }) => (
  <div className="break-words text-xs text-ink-muted [overflow-wrap:anywhere]">
    {s.file_name && (privacy ? HIDDEN : s.file_name)}
    {s.up_to === null && " · The file doesn't say up to which day it goes"}
    {s.basis && BASES[s.basis] && ` · ${BASES[s.basis]}`}
    {s.added_on && s.basis !== "typed" && ` · added ${formatDayMonth(s.added_on)}`}{" "}
    {s.file_id && <OriginalFileButton fileId={s.file_id} />}
  </div>
);

const nameOf = (s: Source, privacy: boolean) => digitsHidden(s.name, privacy);

export const SourceLines: React.FC<{ sources: Source[]; privacy: boolean }> = ({ sources, privacy }) => (
  <ul className="space-y-1.5 pt-1">
    {sources.map((s, i) => (
      <li key={i}>
        <span className="text-ink">{[s.owner, nameOf(s, privacy)].filter(Boolean).join(", ")}</span>:{" "}
        <span className="tabular-nums">{dayText(s)}</span> {s.old && <Badge>Old</Badge>}
        <Origin source={s} privacy={privacy} />
      </li>
    ))}
  </ul>
);

/** Every statement and export behind the figures, the one to download first at the top. */
export const DataAgeList: React.FC<{ panId: string; token: unknown; privacy: boolean }> = ({
  panId,
  token,
  privacy,
}) => {
  const qs = panId ? `?${new URLSearchParams({ pan_id: panId })}` : "";
  const [all, setAll] = useState(false);
  const { data, failed, retry } = useLoaded<DataAge>(`/api/data-age${qs}`, token);
  if (failed) return <LoadError title="How old your data is couldn't be loaded" message={failed} onRetry={retry} />;
  if (!data || data.sources.length === 0) return null;
  const total = data.sources.length;
  // One or two hidden rows aren't worth a button.
  const shown = all || total <= FIRST + 2 ? data.sources : data.sources.slice(0, FIRST);
  return (
    <Card as="section" aria-labelledby="data-age-title" className="space-y-3 p-4 sm:p-5">
      <div className="space-y-0.5">
        <h2 id="data-age-title" className="text-lg font-semibold text-ink">
          How old is my data
        </h2>
        <p className="text-sm text-ink-muted">
          The last day each statement or export covers, oldest first. Prices have their own dates.
        </p>
      </div>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="How old is my data table">
        <table className="cv-ledger-table" aria-labelledby="data-age-title">
          <thead>
            <tr>
              <th>Source</th>
              <th className="num">Updated</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((s, i) => (
              <tr key={i}>
                <td>
                  <div className="font-semibold">{s.owner || "No owner"}</div>
                  <div>{nameOf(s, privacy)}</div>
                  <Origin source={s} privacy={privacy} />
                </td>
                <td className="num whitespace-nowrap">
                  {s.up_to === null ? "—" : formatDayMonth(s.up_to)}
                  {s.days !== null && <div className="text-xs text-ink-muted">{daysAgo(s.days)}</div>}
                  {s.old && (
                    <div>
                      <Badge>Old</Badge>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {total > FIRST + 2 && (
        <Button size="sm" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${total}`}
        </Button>
      )}
    </Card>
  );
};
