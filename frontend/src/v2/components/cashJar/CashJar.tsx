import React, { useState } from "react";
import { Money } from "../../../components/money/Money";
import { Button, Callout, Card, Field, Input, Select } from "../../../components/ui";
import { apiJson } from "../../../lib/api";
import { formatDayMonth } from "../../../lib/istDate";
import { useLoaded } from "../../hooks/useLoaded";
import type { OverviewNavigate } from "../../lib/navigate";
import { count } from "../bank/bankText";
import { LoadError } from "../LoadError";
import { useSaving } from "../loans/saving";
import { ShortMoney } from "../money/ShortMoney";
import { DirectLinks } from "./DirectLinks";
import { EntryRow, hidden } from "./EntryList";
import { JarPicture, type Jar } from "./JarPicture";

type Put = "jar" | "not_tracked" | null;
type OnPut = (txnId: number, put: Put, note?: string) => void;
type Chosen = { way: "in" | "out"; name: string; entries: string[] };

const Fold: React.FC<{ title: React.ReactNode; children: React.ReactNode }> = ({ title, children }) => (
  <details className="border-t border-rule text-sm">
    <summary className="cursor-pointer py-2">{title}</summary>
    <div className="pb-3">{children}</div>
  </details>
);

/** What the jar says: how much should be in hand, and whether everything is explained. */
const JarText: React.FC<{ jar: Jar; privacy: boolean }> = ({ jar, privacy }) => {
  const short = Number(jar.balance) < 0;
  return (
    <>
      <span className="text-sm text-ink-muted">{short ? "Still without a source" : "Cash in hand"}</span>
      <span className={`text-xl font-semibold tabular-nums ${short ? "text-loss" : ""}`}>
        <ShortMoney reach value={short ? jar.balance.replace("-", "") : jar.balance} privacy={privacy} />
      </span>
      <span className="text-xs text-ink-muted">
        {jar.closed
          ? "Closed: all of it is explained"
          : jar.counted
            ? `Counted on ${formatDayMonth(jar.counted.day)}`
            : "All cash in, less all cash out"}
      </span>
    </>
  );
};

const Doubts: React.FC<{ jar: Jar; privacy: boolean }> = ({ jar, privacy }) => {
  const without = Number(jar.missing_without_unconfirmed);
  const lines = [
    jar.below_zero_from &&
      `Some cash was spent before the records show it coming in, first on ${formatDayMonth(jar.below_zero_from)}.`,
    Number(jar.unconfirmed) > 0 && (
      <>
        <Money value={jar.unconfirmed} privacy={privacy} /> of what went out isn't confirmed as cash. Without it,{" "}
        {without === 0 ? "everything is explained." : (
          <>
            <Money value={jar.missing_without_unconfirmed.replace("-", "")} privacy={privacy} />{" "}
            {without > 0 ? "has no source." : jar.counted ? "that came in has no known use." : "is left in hand."}
          </>
        )}
      </>
    ),
    jar.unknown > 0 && `${count(jar.unknown, "entry has", "entries have")} no known amount and is in no total.`,
  ].filter(Boolean);
  return lines.length === 0 ? null : (
    <ul className="space-y-1 text-sm text-ink-muted">{lines.map((line, i) => <li key={i}>{line}</li>)}</ul>
  );
};

const BankRow: React.FC<{ row: Jar["bank_rows"]["rows"][number]; privacy: boolean; busy: boolean; onPut: OnPut }> = ({
  row, privacy, busy, onPut,
}) => {
  const [note, setNote] = useState<string | null>(null);
  return (
    <li className="space-y-2 border-t border-rule py-2">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <p className="font-semibold">
            {row.direction === "in" ? "Withdrawn from" : "Paid into"} {hidden(row.account, privacy)}{" "}
            <Money value={row.amount} privacy={privacy} />
          </p>
          <p className="text-ink-muted">{formatDayMonth(row.day)} · {hidden(row.owner_label, privacy)}</p>
        </div>
        {note === null && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={busy} onClick={() => onPut(row.txn_id, "jar")}>Count as cash {row.direction}</Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => setNote("")}>Don't track</Button>
          </div>
        )}
      </div>
      {note !== null && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            onPut(row.txn_id, "not_tracked", note);
          }}
        >
          <Field label="Why it isn't tracked in cash (optional)">
            <Input autoFocus maxLength={500} value={note} disabled={busy} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <Button type="submit" variant="primary" size="sm" disabled={busy}>Don't track</Button>
          <Button size="sm" disabled={busy} onClick={() => setNote(null)}>Cancel</Button>
        </form>
      )}
    </li>
  );
};

const BankRows: React.FC<{ jar: Jar; privacy: boolean; busy: boolean; onPut: OnPut }> = ({ jar, privacy, busy, onPut }) =>
  jar.bank_rows.rows.length === 0 ? null : (
    <Card as="section" aria-label="Cash at the bank to sort out" className="p-4 text-sm">
      <h2 className="text-md font-semibold">Is this cash in the jar?</h2>
      <p className="pb-2 text-ink-muted">
        Taken out of a bank or paid into one, and not counted yet. What it was used for isn't known.
      </p>
      <ul>
        {jar.bank_rows.rows.map((r) => <BankRow key={r.txn_id} row={r} privacy={privacy} busy={busy} onPut={onPut} />)}
      </ul>
    </Card>
  );

const periodOf = (chosen: string) => (/^\d{4}$/.test(chosen) ? `${chosen}-01-01..${chosen}-12-31` : chosen);

const JarOf: React.FC<{ panId: string; token: unknown; privacy: boolean; onNavigate: OverviewNavigate }> = ({
  panId, token, privacy, onNavigate,
}) => {
  const [days, setDays] = useState("all");
  const [chosen, setChosen] = useState<Chosen | null>(null);
  const query = new URLSearchParams({ period: periodOf(days) });
  if (panId) query.set("pan_id", panId);
  const { data: answer, failed, retry } = useLoaded<Jar>(`/api/cash-jar?${query}`, token);
  // The last one stays while other days load, and with it the choice of days.
  const [data, setData] = useState(answer);
  if (answer && answer !== data) setData(answer);
  const { busy, error, save } = useSaving(retry);
  if (failed) return <LoadError title="Cash in and out couldn't be loaded" message={failed} onRetry={retry} />;
  if (!data) return <p role="status" className="min-h-dvh text-sm text-ink-muted">Adding up cash…</p>;

  const put: OnPut = (txnId, where, note = "") =>
    void save(() =>
      apiJson("/api/cash-jar/bank-row", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ txn_id: txnId, put: where, note }),
      })
    );
  const filtered = panId !== "" || days !== "all";
  const nothing = data.years.length === 0 && data.entries.length === 0 && !filtered;
  const entries = chosen ? data.entries.filter((e) => chosen.entries.includes(e.id)) : data.entries;
  const takeBack = (txnId: number | null) => (
    <Button size="sm" disabled={busy} onClick={() => txnId !== null && put(txnId, null)}>Take it out of here</Button>
  );
  return (
    <div className="space-y-4">
      {error && <Callout tone="error">{error}</Callout>}
      <Card as="section" aria-label="Cash in and out" className="space-y-4 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm text-ink-muted">
            Cash in hand only. Bank accounts and the US wallet aren't in it.
            {filtered && " The jar itself is for everyone and all years."}
          </p>
          {data.years.length > 0 && (
            <Select
              label="Years"
              size="sm"
              className="w-36"
              value={days}
              onValueChange={(next) => {
                setDays(next);
                setChosen(null);
              }}
              options={[
                { value: "all", label: "All years" },
                ...data.years.map((y) => ({ value: y, label: y })),
                ...data.financial_years.map((fy) => ({ value: `fy:${fy}`, label: `FY ${fy}` })),
              ]}
            />
          )}
        </div>
        {nothing ? (
          <p className="text-sm text-ink-muted">
            No cash in or out is saved yet. Load it from a file with <code>chavanni cash load</code>
            {data.bank_rows.rows.length > 0 && ", or count what the bank shows below"}.
          </p>
        ) : (
          <JarPicture jar={data} filtered={filtered} privacy={privacy} chosen={chosen} onChoose={setChosen}>
            <JarText jar={data} privacy={privacy} />
          </JarPicture>
        )}
        <Doubts jar={data} privacy={privacy} />
      </Card>

      <BankRows jar={data} privacy={privacy} busy={busy} onPut={put} />

      {(!nothing || data.daily.count > 0 || data.not_tracked.length > 0) && (
        <Card as="section" aria-label="Every entry" className="p-4">
          <div className="flex min-h-8 flex-wrap items-center justify-between gap-2 pb-2">
            <h2 className="text-md font-semibold">
              {chosen ? hidden(chosen.name, privacy) : count(entries.length, "entry", "entries")}
            </h2>
            {chosen ? (
              <Button size="sm" onClick={() => setChosen(null)}>Show all</Button>
            ) : (
              <span className="text-sm text-ink-muted">Amount, and running balance</span>
            )}
          </div>
          <ul>
            {entries.map((e) => (
              <EntryRow key={e.id} entry={e} privacy={privacy} onNavigate={onNavigate}>
                <DirectLinks entry={e} linkable={data.linkable} privacy={privacy} onSaved={retry} />
                {e.movable && takeBack(e.txn_id)}
              </EntryRow>
            ))}
          </ul>
          {data.without_day > 0 && (
            <p className="border-t border-rule py-2 text-sm text-ink-muted">
              {count(data.without_day, "entry without a date is", "entries without a date are")} only in All years.
            </p>
          )}
          {data.daily.count > 0 && (
            <Fold
              title={
                <>
                  Daily spending, assumed: {count(data.daily.count, "small withdrawal")},{" "}
                  <Money value={data.daily.amount} privacy={privacy} />
                </>
              }
            >
              <p className="text-ink-muted">
                Bank withdrawals of up to <Money value={data.daily.limit} privacy={privacy} /> each are taken to be spent on
                daily needs. The same amount comes in and goes out, so the jar doesn't change and they aren't drawn.
              </p>
            </Fold>
          )}
          {data.not_tracked.length > 0 && (
            <Fold title={`Not tracked in cash: ${count(data.not_tracked.length, "bank payment")}`}>
              <ul>
                {data.not_tracked.map((e) => (
                  <EntryRow key={e.id} entry={e} privacy={privacy} onNavigate={onNavigate}>
                    {e.movable && takeBack(e.txn_id)}
                  </EntryRow>
                ))}
              </ul>
            </Fold>
          )}
        </Card>
      )}
    </div>
  );
};

/** Cash in hand as a jar: what came in, what went out, and whether the two agree. */
// A stream chosen for one person may not be there for the next.
const CashJar: React.FC<React.ComponentProps<typeof JarOf>> = (props) => <JarOf key={props.panId} {...props} />;

export default CashJar;
