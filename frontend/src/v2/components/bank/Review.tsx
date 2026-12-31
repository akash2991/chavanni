import React, { useEffect, useRef, useState } from "react";
import type { components } from "../../../api/schema";
import { Rupees } from "./bankShared";
import { LoadError } from "../LoadError";
import { Button, Card } from "../../../components/ui";
import { useLoaded } from "../../hooks/useLoaded";
import { formatDayMonth } from "../../../lib/istDate";
import { accountText, count, payeeText, type BankOverview } from "./bankText";
import { CategoryPicker } from "./CategoryPicker";
import { PaymentNote } from "./PaymentNote";
import { REVIEW_TITLE_ID } from "./ToDo";
import type { Decisions } from "./useDecisions";

type Answer = components["schemas"]["BankReviewResponse"];
type Group = Answer["groups"][number];

const STEP = 10;

const GroupRow: React.FC<{
  group: Group;
  data: BankOverview;
  labels: Map<string, string>;
  privacy: boolean;
  decisions: Decisions;
  onFiled: () => void;
}> = ({ group: g, data, labels, privacy, decisions, onFiled }) => {
  const [open, setOpen] = useState(false);
  const name = payeeText(g.payee, privacy);
  const accounts = new Map(data.accounts.map((a) => [a.id, accountText(a, privacy)]));
  const others = g.also.reduce((sum, a) => sum + a.count, 0);
  const ids = g.payments.map((p) => p.id);
  const note = (p: Group["payments"][number]) => (
    <PaymentNote
      payment={{ txnId: p.id, direction: g.direction, about: p.about }}
      name={`${name}, ${formatDayMonth(p.day)}`}
      friends={data.friends}
      privacy={privacy}
      hideOffer={g.suggestion !== null}
      decisions={decisions}
      onFiled={onFiled}
    />
  );
  return (
    <li className="space-y-2 border-t border-rule px-4 py-3 first:border-t-0">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 tabIndex={-1} className="text-base font-semibold break-words [overflow-wrap:anywhere]">{name}</h3>
          <Button variant="link" size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
            {g.payments.length === 1 ? formatDayMonth(g.payments[0].day) : count(g.payments.length, "payment")}, {open ? "hide" : "show"}
          </Button>
        </div>
        <div className="shrink-0 text-right">
          <div className="font-semibold tabular-nums">
            <Rupees value={g.amount} privacy={privacy} whole />
          </div>
          <div className="text-xs text-ink-muted">{g.direction === "in" ? "Money in" : "Money out"}</div>
        </div>
      </div>
      {open && (
        <ul className="space-y-1.5 border-l-2 border-rule-strong pl-3 text-sm">
          {g.payments.map((p) => (
            <li key={p.id} className="flex items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                {formatDayMonth(p.day)} · {accounts.get(p.account_id)}
                {!privacy && <div className="text-xs text-ink-muted break-words [overflow-wrap:anywhere]">{p.narration}</div>}
                {g.payments.length > 1 && note(p)}
              </div>
              <span className="shrink-0"><Rupees value={p.amount} privacy={privacy} /></span>
            </li>
          ))}
        </ul>
      )}
      {g.payments.length === 1 && note(g.payments[0])}
      {g.suggestion && (
        <p className="text-sm">
          Suggestion: <strong>{labels.get(g.suggestion.category) ?? g.suggestion.category}</strong>.{" "}
          <span className="text-ink-muted">{privacy ? "The reason is hidden in privacy mode." : g.suggestion.why}</span>{" "}
          <Button
            size="sm"
            disabled={decisions.busy}
            onClick={async () => {
              const { category } = g.suggestion!;
              if (await decisions.file({ txn_ids: ids, category, always: false }, labels.get(category) ?? category)) onFiled();
            }}
          >
            Use it
          </Button>
        </p>
      )}
      <CategoryPicker
        data={data}
        txnIds={ids}
        direction={g.direction}
        hasPayee={g.has_payee}
        label={`Category for ${name}`}
        alwaysNote={
          others > 0
            ? `Also changes ${count(others, "other payment")}, now ${g.also.map((a) => labels.get(a.category) ?? a.category).join(", ")}`
            : undefined
        }
        decisions={decisions}
        onFiled={onFiled}
      />
    </li>
  );
};

/** What Chavanni couldn't file, by payee, largest first. One choice files a whole group. */
export const Review: React.FC<{
  data: BankOverview;
  owner: string;
  refreshToken: number;
  privacy: boolean;
  decisions: Decisions;
}> = ({ data, owner, refreshToken, privacy, decisions }) => {
  const [limit, setLimit] = useState(STEP);
  const url = `/api/bank/review?limit=${limit}${owner ? `&owner=${encodeURIComponent(owner)}` : ""}`;
  const { data: loaded, failed, retry } = useLoaded<Answer>(url, refreshToken);
  const [last, setLast] = useState<{ owner: string; answer: Answer } | null>(null);
  if (loaded && loaded !== last?.answer) setLast({ owner, answer: loaded });
  const found = loaded ?? (last?.owner === owner ? last.answer : null);
  // The group filed last goes away, so the keyboard moves on to the one that takes its place.
  const list = useRef<HTMLUListElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const next = useRef<number | null>(null);
  useEffect(() => {
    if (next.current === null || !loaded) return;
    const rows = list.current?.querySelectorAll<HTMLElement>("h3") ?? [];
    (rows[Math.min(next.current, rows.length - 1)] ?? title.current)?.focus();
    next.current = null;
  }, [loaded]);
  const labels = new Map(data.categories.map((c) => [c.key, c.label]));
  return (
    <section className="min-w-0 space-y-2">
      <h2 ref={title} id={REVIEW_TITLE_ID} tabIndex={-1} className="text-lg font-semibold tracking-tight">Needs your help</h2>
      {failed && <LoadError title="These payments couldn't be loaded" message={failed} onRetry={retry} />}
      {!found && !failed && <Card className="h-40 animate-pulse" aria-busy="true" />}
      {found && !failed && (
        <>
          <p className="text-base text-ink-muted" role="status">
            {found.count === 0 ? (
              "Every payment has a category."
            ) : (
              <>
                {found.count.toLocaleString("en-IN")} left without a category, <Rupees value={found.amount} privacy={privacy} whole />,
                from every month. The largest come first.
              </>
            )}
          </p>
          {found.groups.length > 0 && (
            <Card>
              <ul ref={list}>
                {found.groups.map((g, i) => (
                  <GroupRow
                    key={g.payments[0].id}
                    group={g}
                    data={data}
                    labels={labels}
                    privacy={privacy}
                    decisions={decisions}
                    onFiled={() => (next.current = i)}
                  />
                ))}
              </ul>
              {found.group_count > found.groups.length && (
                <div className="border-t border-rule px-4 py-2">
                  <Button size="sm" onClick={() => setLimit(limit + STEP)}>
                    Show more ({(found.group_count - found.groups.length).toLocaleString("en-IN")} payees left)
                  </Button>
                </div>
              )}
            </Card>
          )}
        </>
      )}
    </section>
  );
};
