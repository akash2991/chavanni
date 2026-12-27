import React, { useEffect, useRef, useState } from "react";
import type { components } from "../../../api/schema";
import { errorText, postJson, Rupees } from "../../../components/bank/bankShared";
import { LoadError } from "../../../components/common/LoadError";
import { Button, Card, cx, Field, IconButton, Input } from "../../../components/ui";
import { Search, X } from "../../../components/ui/icons";
import { count, payeeText, type BankOverview } from "./bankText";
import { CategoryPicker } from "./CategoryPicker";
import type { PaymentActions } from "./PaymentDetail";
import { focusRow, Results } from "./Results";

type Found = components["schemas"]["BankFindResponse"];

const STEP = 100;
const MOST = 500;

/** One box for anything copied from a statement; each result says why the payment was made. */
export const FindPayment: React.FC<
  {
    data: BankOverview;
    /** The person chosen in the header, or "" for everyone. */
    owner: string;
    /** Typed in the quick search before the page opened. */
    initialText: string;
    refreshToken: number;
    privacy: boolean;
    /** Whether results are showing, so the page can put its views away. */
    onSearching: (searching: boolean) => void;
  } & PaymentActions
> = ({ data, owner, initialText, refreshToken, privacy, onSearching, onAddStatement, ...actions }) => {
  const [typed, setTyped] = useState(initialText);
  const [everyone, setEveryone] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [limit, setLimit] = useState(STEP);
  const [found, setFound] = useState<{ text: string; scope: string; data: Found } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const section = useRef<HTMLElement>(null);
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
      postJson<Found>("/api/bank/find", { text, owner: scope || null, limit })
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
  }, [text, scope, limit, attempt, refreshToken]);

  const type = (next: string) => {
    setTyped(next);
    setLimit(STEP);
  };
  const addStatement = () => {
    type("");
    onAddStatement();
  };
  const results = text ? found?.data : undefined;
  // Who and what the results on screen are for, while the next ones load.
  const person = data.owners.find((o) => o.id === found?.scope)?.label;
  const records = results ? results.total - results.bank_rows : 0;
  const closest = results?.results[0]?.how === "closest";
  const loading = found?.text !== text || found.scope !== scope;
  return (
    <section ref={section} aria-label="Find a transaction" className="space-y-3">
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
              <IconButton
                label="Clear search"
                size="sm"
                onClick={() => {
                  type("");
                  setEveryone(false);
                  input.current?.focus();
                }}
              >
                <X />
              </IconButton>
            ) : undefined
          }
          onChange={(e) => type(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown" && focusRow(section.current, 0)) e.preventDefault();
          }}
        />
      </Field>
      {text && failed && (
        <LoadError title="The search didn't work" message={failed} onRetry={() => setAttempt((n) => n + 1)} />
      )}
      {text && !failed && !results && <Card className="h-40 animate-pulse" aria-busy="true" />}
      {results && !failed && (
        <div className={cx("space-y-3", loading && "opacity-60")} aria-busy={loading}>
          <p className="text-sm text-ink-muted" role="status">
            {results.total === 0 ? "Nothing found" : (
              <>
                {closest && "Nothing fits all of it. The closest: "}
                {results.bank_rows > 0 && (
                  <>
                    {count(results.bank_rows, "bank row")} · Out <Rupees value={results.amount_out} privacy={privacy} /> ·
                    In <Rupees value={results.amount_in} privacy={privacy} />
                  </>
                )}
                {results.bank_rows > 0 && records > 0 && " · "}
                {records > 0 && count(records, "investment record without a payment", "investment records without a payment")}
              </>
            )}
            , for {person ?? "everyone"}
            {results.total > results.results.length && `, showing the newest ${results.results.length}`}.{" "}
            {person && results.elsewhere > 0 && (
              <>
                {results.elsewhere} more for someone else.{" "}
                <Button variant="link" size="sm" onClick={() => setEveryone(true)}>
                  Show
                </Button>
              </>
            )}
          </p>
          {results.same_payee && (
            <div className="space-y-1">
              <p className="text-sm">
                File all {results.same_payee.txn_ids.length} payments {results.same_payee.direction === "in" ? "from" : "to"}{" "}
                <strong>{payeeText(results.same_payee.payee, privacy)}</strong> under one category:
              </p>
              <CategoryPicker
                data={data}
                txnIds={results.same_payee.txn_ids}
                direction={results.same_payee.direction}
                hasPayee
                label="Category for all of these"
                decisions={actions.decisions}
              />
            </div>
          )}
          {results.total === 0 && (
            <Card className="p-5 text-ink-muted">
              No payment or investment record fits this. Try only the reference number, or only the amount and
              date. If it should be here, its statement may not be imported yet.{" "}
              <Button variant="link" size="sm" onClick={addStatement}>
                Add a statement →
              </Button>
            </Card>
          )}
          {results.results.length > 0 && (
            <Results
              // Another search starts with its own rows closed.
              key={`${found?.text}|${found?.scope}`}
              rows={results.results}
              data={data}
              privacy={privacy}
              onAddStatement={addStatement}
              {...actions}
            />
          )}
          {results.total > results.results.length && results.results.length < MOST && (
            <Button size="sm" onClick={() => setLimit(Math.min(MOST, limit + STEP))}>
              Show more
            </Button>
          )}
        </div>
      )}
    </section>
  );
};
