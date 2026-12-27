import React, { useEffect, useRef, useState } from "react";
import type { components } from "../../api/schema";
import { formatDayMonth } from "../../lib/istDate";
import { screenText } from "../../lib/privacy";
import { LoadError } from "../common/LoadError";
import { Badge, Button, Card, cx, Field, IconButton, Input } from "../ui";
import { Search, X } from "../ui/icons";
import { CategoryDialog } from "./BankTransactionsTab";
import { errorText, postJson, Rupees, type BankOverview, type BankTransaction } from "./bankShared";

type Found = components["schemas"]["BankFindResponse"];
type Result = Found["results"][number];

const HOW: Record<Result["how"], string> = {
  exact: "Exact match",
  all: "Matches everything you typed",
  closest: "Closest match",
};
const HIDDEN = "Hidden in privacy mode";

const Fact: React.FC<{ name: string; children: React.ReactNode }> = ({ name, children }) => (
  <div className="min-w-0">
    <dt className="text-xs text-ink-muted">{name}</dt>
    <dd className="break-words [overflow-wrap:anywhere]">{children}</dd>
  </div>
);

const ResultCard: React.FC<{
  result: Result;
  category?: string;
  privacy: boolean;
  onCategory: () => void;
  onOpenReconcile: () => void;
  onAddStatement: () => void;
  onOpenHolding: (instrumentId: number) => void;
}> = ({ result: r, category, privacy, onCategory, onOpenReconcile, onAddStatement, onOpenHolding }) => {
  const act = { category: onCategory, link: onOpenReconcile, statement: onAddStatement };
  const actLabel = { category: "Choose a category", link: "Open Reconcile", statement: "Add a statement" };
  return (
    <Card as="article" className="space-y-3 p-4 text-sm" aria-label={`${r.payee}, ${formatDayMonth(r.day)}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-md font-semibold break-words [overflow-wrap:anywhere]">{r.payee}</div>
          <div className="text-ink-muted">
            {formatDayMonth(r.day)} · {r.owner_label}, {r.account}
          </div>
        </div>
        <div className="shrink-0 text-right text-md font-semibold">
          {r.direction === "in" ? "+ " : "− "}
          <Rupees value={r.amount} privacy={privacy} />
          <div className="text-xs font-normal text-ink-muted">{r.direction === "in" ? "Money in" : "Money out"}</div>
        </div>
      </div>

      <div className="space-y-1.5 border-l-2 border-rule-strong pl-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">{screenText(r.title, privacy)}</span>
          {!r.explained && <Badge tone="warning">Not explained</Badge>}
        </div>
        {r.detail && <p className="text-ink-muted">{screenText(r.detail, privacy)}</p>}
        {r.paid_for.length > 0 && (
          <ul className="space-y-1.5">
            {r.paid_for.map((p, i) => (
              <li key={i} className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="break-words">{p.name}</div>
                  <div className="text-xs text-ink-muted">
                    {formatDayMonth(p.day)}
                    {p.units && ` · ${p.units} units`}
                    {p.usd && ` · ${privacy ? "$••••" : `$${p.usd}`}`}
                  </div>
                  {p.instrument_id !== null && (
                    <Button variant="link" size="sm" onClick={() => onOpenHolding(p.instrument_id!)}>
                      Open holding →
                    </Button>
                  )}
                </div>
                <span className="shrink-0">
                  <Rupees value={p.amount} privacy={privacy} />
                </span>
              </li>
            ))}
          </ul>
        )}
        {r.todo.map((t) => (
          <p key={t.text}>
            {screenText(t.text, privacy)}{" "}
            <Button variant="link" size="sm" onClick={act[t.action]}>
              {actLabel[t.action]} →
            </Button>
          </p>
        ))}
      </div>

      <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
        {r.transaction && (
          <Fact name="Category">
            {category}{" "}
            <Button variant="link" size="sm" aria-label={`Change category of ${r.payee}, now ${category}`} onClick={onCategory}>
              Change
            </Button>
            <div className="text-xs text-ink-muted">{screenText(r.transaction.reason, privacy)}</div>
          </Fact>
        )}
        {r.transaction && <Fact name="Method">{r.method ?? "The bank doesn't say"}</Fact>}
        {r.narration !== null && <Fact name="Bank's text">{privacy ? HIDDEN : r.narration}</Fact>}
        {r.transaction && (
          <Fact name="Reference">{privacy ? HIDDEN : r.reference ?? "None in its own column"}</Fact>
        )}
        <Fact name="Where this came from">
          {r.source ? (
            <>
              {r.source.file_name}
              {r.source.row !== null && `, row ${r.source.row}`}
              {r.source.period_from && r.source.period_to && (
                <div className="text-xs text-ink-muted">
                  Statement for {formatDayMonth(r.source.period_from)} to {formatDayMonth(r.source.period_to)}
                </div>
              )}
            </>
          ) : (
            "No single file is known"
          )}
        </Fact>
      </dl>
    </Card>
  );
};

/** One box for anything copied from a statement; each result says why the payment was made. */
export const FindTransaction: React.FC<{
  data: BankOverview;
  /** The person chosen in the filters, or "" for everyone. */
  owner: string;
  /** Typed in the quick search before the page opened. */
  initialText: string;
  privacy: boolean;
  /** Whether results are showing, so the page can put its views away. */
  onSearching: (searching: boolean) => void;
  onChanged: () => void;
  onOpenReconcile: () => void;
  onAddStatement: () => void;
  onOpenHolding: (instrumentId: number) => void;
}> = ({
  data, owner, initialText, privacy, onSearching, onChanged, onOpenReconcile, onAddStatement, onOpenHolding,
}) => {
  const [typed, setTyped] = useState(initialText);
  const [everyone, setEveryone] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [found, setFound] = useState<{ text: string; scope: string; data: Found } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [editing, setEditing] = useState<BankTransaction | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const text = typed.trim();
  const scope = everyone ? "" : owner;

  useEffect(() => onSearching(text !== ""), [text, onSearching]);
  useEffect(() => {
    if (!text) {
      setFound(null);
      setFailed(null);
      return;
    }
    let current = true;
    const timer = window.setTimeout(() => {
      // In the body, never the URL: a reference is personal, and URLs are logged.
      postJson<Found>("/api/bank/find", { text, owner: scope || null })
        .then((answer) => {
          if (!current) return;
          setFound({ text, scope, data: answer });
          setFailed(null);
        })
        .catch((err) => current && setFailed(errorText(err)));
    }, 300);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [text, scope, attempt]);

  const clear = () => {
    setTyped("");
    setEveryone(false);
    input.current?.focus();
  };
  const close = (then: () => void) => () => {
    setTyped("");
    then();
  };
  const labels = new Map(data.categories.map((c) => [c.key, c.label]));
  const results = text ? found?.data : undefined;
  // Who and what the results on screen are for, while the next ones load.
  const person = data.owners.find((o) => o.id === found?.scope)?.label;
  const loading = found?.text !== text || found.scope !== scope;
  return (
    <section aria-label="Find a transaction" className="space-y-3">
      <Field
        label="Find a transaction"
        description="Paste a reference number or a whole line from a statement, or type a name, amount or date."
      >
        <Input
          ref={input}
          value={typed}
          maxLength={1000}
          autoComplete="off"
          placeholder="Such as Sample Fund 1,50,000 or 5 Aug 2025"
          icon={<Search />}
          end={
            typed ? (
              <IconButton label="Clear search" size="sm" onClick={clear}>
                <X />
              </IconButton>
            ) : undefined
          }
          onChange={(e) => setTyped(e.target.value)}
        />
      </Field>
      {text && failed && (
        <LoadError title="The search didn't work" message={failed} onRetry={() => setAttempt((n) => n + 1)} />
      )}
      {text && !failed && !results && <Card className="h-40 animate-pulse" aria-busy="true" />}
      {results && !failed && (
        <div className={cx("space-y-3", loading && "opacity-60")} aria-busy={loading}>
          <p className="text-sm text-ink-muted" role="status">
            {results.total === 0
              ? "Nothing found"
              : `${HOW[results.results[0].how]}: ${results.total} found`}
            {results.total > results.results.length && `, showing the first ${results.results.length}`}
            {person ? `, for ${person} only. ` : ", among everyone. "}
            {person && (
              <Button variant="link" size="sm" onClick={() => setEveryone(true)}>
                Search everyone{results.elsewhere > 0 && ` (${results.elsewhere} more)`}
              </Button>
            )}
          </p>
          {results.total === 0 && (
            <Card className="p-5 text-ink-muted">
              No payment or investment record fits this. Try only the reference number, or only the amount and
              date. If it should be here, its statement may not be imported yet.{" "}
              <Button variant="link" size="sm" onClick={close(onAddStatement)}>
                Add a statement →
              </Button>
            </Card>
          )}
          {results.results.map((r, i) => (
            <ResultCard
              key={r.transaction?.id ?? `record-${i}`}
              result={r}
              category={r.transaction ? labels.get(r.transaction.category) ?? r.transaction.category : undefined}
              privacy={privacy}
              onCategory={() => setEditing(r.transaction)}
              onOpenReconcile={onOpenReconcile}
              onAddStatement={close(onAddStatement)}
              onOpenHolding={onOpenHolding}
            />
          ))}
        </div>
      )}
      {editing && (
        <CategoryDialog
          row={editing}
          data={data}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            setAttempt((n) => n + 1);
            onChanged();
          }}
        />
      )}
    </section>
  );
};
