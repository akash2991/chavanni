import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Button, Card } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { useLoaded } from "../../hooks/useLoaded";
import type { Decisions } from "../bank/useDecisions";
import { digitsHidden, payeeText } from "../bank/bankText";
import { LoadError } from "../LoadError";
import { Money } from "../../../components/money/Money";

type Work = components["schemas"]["WorkPayload"];
type Answer = components["schemas"]["ConfidenceWorkResponse"];

const STEP = 8;
const WHO: Record<string, string> = {
  claude: "Claude can check",
  document: "Needs a document",
  answer: "Needs your answer",
};
/** What the bank calls someone is hidden with the amounts, as on the Bank page. */
const BY_PAYEE = new Set(["bank", "family", "recurring"]);

const Line: React.FC<{
  work: Work;
  privacy: boolean;
  decisions: Decisions;
  onOpenPath: (path: string) => void;
}> = ({ work: w, privacy, decisions, onOpenPath }) => {
  const [open, setOpen] = useState(false);
  const name = BY_PAYEE.has(w.area) ? payeeText(w.name, privacy) : digitsHidden(w.name, privacy);
  return (
    <li className="space-y-1 border-t border-rule px-4 py-3 first:border-t-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <span className="min-w-0 font-semibold break-words [overflow-wrap:anywhere]">{name}</span>
        <span className="tabular-nums">
          <span className="font-semibold">
            {w.amount === null ? "Amount not known" : <Money value={w.difference ?? w.amount} privacy={privacy} />}
          </span>
          {w.difference !== null && <span className="text-sm text-ink-muted"> in doubt</span>}
          {w.count > 1 && <span className="text-sm text-ink-muted"> in {w.count.toLocaleString("en-IN")}</span>}
        </span>
      </div>
      <p className="text-sm text-ink-muted">
        {w.level} {w.level_name}. {w.reason}
      </p>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        {w.who && w.step && (
          <span className="mr-auto min-w-0">
            <span className="font-semibold">{WHO[w.who]}:</span> {w.step}
          </span>
        )}
        {w.confirm_category !== null && (
          <Button
            size="sm"
            loading={decisions.busy}
            aria-label={`Yes, this is right: ${name}`}
            onClick={() =>
              void decisions.file({ txn_ids: w.confirm_txn_ids, category: w.confirm_category, always: false }, "confirmed")
            }
          >
            Yes, that's right
          </Button>
        )}
        {w.count > 1 && (
          <Button variant="link" size="sm" aria-expanded={open} aria-label={`${open ? "Hide" : "Show"} some of ${name}`} onClick={() => setOpen(!open)}>
            {open ? "Hide" : "Show some"}
          </Button>
        )}
        <Button variant="link" size="sm" aria-label={`Open ${name}`} onClick={() => onOpenPath(w.link)}>
          Open →
        </Button>
      </div>
      {open && (
        <ul className="space-y-0.5 text-sm text-ink-muted">
          {w.examples.map((e, i) => (
            <li key={i} className="flex justify-between gap-3">
              <span className="min-w-0 break-words">
                {[e.day && formatDayMonth(e.day), e.person, BY_PAYEE.has(w.area) ? payeeText(e.name, privacy) : digitsHidden(e.name, privacy)]
                  .filter(Boolean).join(" · ")}
              </span>
              <Money value={e.amount} privacy={privacy} />
            </li>
          ))}
        </ul>
      )}
    </li>
  );
};

/** A few lines, the largest doubts first. Each is everything that one answer or document settles. */
export const Worklist: React.FC<{
  /** The person, dates, area and level, as the address has them. */
  query: string;
  title: string;
  token: unknown;
  privacy: boolean;
  decisions: Decisions;
  onOpenPath: (path: string) => void;
}> = ({ query, title, token, ...rest }) => {
  const [more, setMore] = useState({ of: query, limit: STEP });
  const limit = more.of === query ? more.limit : STEP;
  const { data: found, failed, retry } = useLoaded<Answer>(`/api/confidence/work?${query}&limit=${limit}`, token);
  const [last, setLast] = useState<{ of: string; found: Answer } | null>(null);
  if (found && found !== last?.found) setLast({ of: query, found });
  // More lines load under those already read.
  const data = found ?? (failed === null && last?.of === query ? last.found : null);
  const left = data ? data.total - data.items.length : 0;
  return (
    <section aria-label={title} aria-busy={!found && !failed} className="space-y-2">
      <h2 className="text-lg font-semibold">{title}</h2>
      {failed && <LoadError title="This list couldn't be loaded" message={failed} onRetry={retry} />}
      {!data && !failed && <p role="status" className="text-sm text-ink-muted">Loading…</p>}
      {data?.total === 0 && <Card className="p-4 text-ink-muted">Nothing here.</Card>}
      {data && data.items.length > 0 && (
        <Card>
          <ul>
            {data.items.map((w) => <Line key={w.key} work={w} {...rest} />)}
          </ul>
        </Card>
      )}
      {left > 0 && limit < 200 && (
        <Button variant="link" size="sm" onClick={() => setMore({ of: query, limit: Math.min(limit * 3, 200) })}>
          Show more ({left.toLocaleString("en-IN")} left)
        </Button>
      )}
    </section>
  );
};
