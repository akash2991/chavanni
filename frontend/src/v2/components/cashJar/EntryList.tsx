import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Money } from "../../../components/money/Money";
import { Badge, Button } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { screenText } from "../../../lib/privacy";
import type { OverviewNavigate } from "../../lib/navigate";
import { digitsHidden } from "../bank/bankText";
import { ArrowDownLeft, ArrowUpRight } from "../icons";

export type Entry = components["schemas"]["CashEntryDto"];

const KNOWN: Record<Entry["known"], string> = { bank: "Bank statement", app: "Record in the app", said: "Your word" };
const UNSURE: Record<Entry["unsure"][number]["about"], string> = {
  day: "Day", amount: "Amount", purpose: "Purpose", cash: "Paid in cash",
};

export const hidden = (text: string, privacy: boolean) => digitsHidden(screenText(text, privacy), privacy);

const Details: React.FC<{
  entry: Entry;
  privacy: boolean;
  onNavigate: OverviewNavigate;
  children?: React.ReactNode;
}> = ({ entry, privacy, onNavigate, children }) => {
  const instrumentId = entry.instrument_id;
  return (
    <div className="space-y-2 pb-3 pl-8 text-sm">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1">
        <dt className="text-ink-muted">Proof</dt>
        <dd>
          {KNOWN[entry.known]}
          {entry.part_of_record && ", a part of it"}
          {entry.txn_id !== null && (
            <Button variant="link" size="sm" className="ml-2" onClick={() => onNavigate("bank")}>Open Bank →</Button>
          )}
          {entry.txn_id === null && instrumentId !== null && (
            <Button variant="link" size="sm" className="ml-2" onClick={() => onNavigate("holdings", { instrumentId })}>
              Open the investment →
            </Button>
          )}
        </dd>
        <dt className="text-ink-muted">Person</dt>
        <dd>{hidden(entry.owner_label, privacy) || "— (its record has several owners, or none)"}</dd>
        {entry.less.map((less) => (
          <React.Fragment key={less.what}>
            <dt className="text-ink-muted">Less</dt>
            <dd><Money value={less.amount} privacy={privacy} />, {hidden(less.what, privacy)}</dd>
          </React.Fragment>
        ))}
        {entry.unsure.map((u) => (
          <React.Fragment key={u.about}>
            <dt className="text-ink-muted">{UNSURE[u.about]}</dt>
            <dd>Not confirmed. {hidden(u.why, privacy)}</dd>
          </React.Fragment>
        ))}
        {entry.note && (
          <>
            <dt className="text-ink-muted">Note</dt>
            <dd className="break-words">{hidden(entry.note, privacy)}</dd>
          </>
        )}
      </dl>
      {children}
    </div>
  );
};

/** One entry; pressing it shows what it is known from. */
export const EntryRow: React.FC<{
  entry: Entry;
  privacy: boolean;
  onNavigate: OverviewNavigate;
  children?: React.ReactNode;
}> = ({ entry, privacy, onNavigate, children }) => {
  const [open, setOpen] = useState(false);
  const isIn = entry.direction === "in";
  const Arrow = isIn ? ArrowDownLeft : ArrowUpRight;
  const unsure = entry.unsure.filter((u) => u.about !== "day" || entry.day !== null);
  return (
    <li className="border-t border-rule">
      <button
        type="button"
        aria-expanded={open}
        className="grid w-full cursor-pointer grid-cols-[1.25rem_minmax(0,1fr)_auto] items-start gap-x-3 py-2 text-left text-sm hover:bg-surface-hover"
        onClick={() => setOpen(!open)}
      >
        <Arrow aria-hidden className="mt-0.5 size-4 text-ink-muted" />
        <span className="min-w-0">
          <span className="block font-semibold">
            {entry.direction !== "not_tracked" && <span className="sr-only">{isIn ? "Cash in: " : "Cash out: "}</span>}
            {hidden(entry.what, privacy)}
          </span>
          <span className="flex flex-wrap items-center gap-x-2 text-ink-muted">
            {entry.day ? formatDayMonth(entry.day) : <Badge>No date</Badge>}
            {entry.owner_label && <span>{hidden(entry.owner_label, privacy)}</span>}
            <span>{KNOWN[entry.known]}</span>
            {unsure.length > 0 && (
              <Badge tone="warning">{unsure.map((u) => UNSURE[u.about]).join(", ")} not confirmed</Badge>
            )}
          </span>
          {entry.direct.map((d) => (
            <span key={d.entry} className="block text-ink-muted">
              {!d.whole && <><Money value={d.amount} privacy={privacy} />{" "}</>}
              {isIn ? (d.whole ? "Went to " : "went to ") : d.whole ? "From " : "from "}
              {hidden(d.name, privacy)}
            </span>
          ))}
          {[...entry.problems, ...entry.not_direct.map((n) => n.why)].map((p) => (
            <span key={p} className="block text-warning">{hidden(p, privacy)}</span>
          ))}
        </span>
        <span className="text-right tabular-nums">
          <span className="block font-semibold">
            {entry.amount !== null && entry.direction !== "not_tracked" && <span aria-hidden>{isIn ? "+" : "−"}</span>}
            <Money value={entry.amount} privacy={privacy} />
          </span>
          {entry.direction !== "not_tracked" && (
            <span className="block text-ink-muted">
              <span className="sr-only">Balance after it: </span>
              <Money value={entry.balance} privacy={privacy} />
            </span>
          )}
        </span>
      </button>
      {open && <Details entry={entry} privacy={privacy} onNavigate={onNavigate}>{children}</Details>}
    </li>
  );
};
