import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { Money } from "../../../components/money/Money";
import { Button, Callout, Field, Input, Select } from "../../../components/ui";
import { apiJson } from "../../../lib/api";
import { formatDayMonth } from "../../../lib/istDate";
import { typedNumber, useSaving } from "../loans/saving";
import { hidden, type Entry } from "./EntryList";
import type { Jar } from "./JarPicture";

type Change = components["schemas"]["CashDirectRequest"];

/** Where an entry's cash went, or came from, past the pool: to say it, change it or take it away. */
export const DirectLinks: React.FC<{
  entry: Entry;
  linkable: Jar["linkable"];
  privacy: boolean;
  onSaved: () => void;
}> = ({ entry, linkable, privacy, onSaved }) => {
  // The other entry of the link being changed, "" for a new one, and null when the form is closed.
  const [editing, setEditing] = useState<string | null>(null);
  const [other, setOther] = useState("");
  const [amount, setAmount] = useState("");
  const { busy, error, save } = useSaving(() => {
    setEditing(null);
    onSaved();
  });
  const isIn = entry.direction === "in";
  const title = isIn ? "Went directly to" : "Came directly from";
  const pair = (id: string) => (isIn ? { source: entry.id, use: id } : { source: id, use: entry.id });
  const send = (change: Partial<Change>) =>
    void save(() =>
      apiJson("/api/cash-jar/direct", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ take_away: null, link: null, ...change }),
      })
    );
  const open = (id: string, typed: string) => {
    setEditing(id);
    setOther(id);
    setAmount(typed);
  };
  const isLeft = Number(linkable.find((x) => x.id === entry.id)?.pooled ?? 0) > 0;
  const choices = linkable.filter(
    (x) => x.direction !== entry.direction &&
      (x.id === editing || (Number(x.pooled) > 0 && !entry.direct.some((d) => d.entry === x.id)))
  );
  const takeAway = (id: string, what: string) => (
    <Button size="sm" variant="ghost" disabled={busy} aria-label={`Take away: ${what}`} onClick={() => send({ take_away: pair(id) })}>
      Take away
    </Button>
  );
  return (
    <div className="space-y-2">
      {error && <Callout tone="error">{error}</Callout>}
      {editing === null && entry.direct.map((d) => {
        const what = hidden(d.what, privacy);
        return (
          <div key={d.entry} className="flex flex-wrap items-center gap-2">
            <span>{title} {what}, <Money value={d.amount} privacy={privacy} /></span>
            <Button size="sm" disabled={busy} aria-label={`Change: ${what}`} onClick={() => open(d.entry, d.whole ? "" : d.amount)}>
              Change
            </Button>
            {takeAway(d.entry, what)}
          </div>
        );
      })}
      {editing === null && entry.not_direct.map((n) => (
        <div key={n.entry} className="flex flex-wrap items-center gap-2">
          <span className="text-warning">{hidden(n.why, privacy)}</span>
          {takeAway(n.entry, hidden(n.why, privacy))}
        </div>
      ))}
      {editing === null && isLeft && choices.length > 0 && (
        <Button size="sm" onClick={() => open("", "")}>{title}…</Button>
      )}
      {editing !== null && (
        <form
          aria-label={title}
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!other) return;
            send({
              take_away: editing ? pair(editing) : null,
              link: { ...pair(other), amount: typedNumber(amount) || null },
            });
          }}
        >
          <Field label={title}>
            <Select
              label={title}
              value={other}
              disabled={busy}
              placeholder="Choose an entry"
              onValueChange={setOther}
              options={choices.map((x) => ({
                value: x.id,
                label: `${hidden(x.what, privacy)}, ${x.day ? formatDayMonth(x.day) : "no date"}`,
                hint: <><Money value={x.pooled} privacy={privacy} /> not linked</>,
              }))}
            />
          </Field>
          <Field label="Amount (₹)">
            <Input
              inputMode="decimal"
              autoComplete="off"
              placeholder="As much as fits"
              type={privacy ? "password" : "text"}
              value={amount}
              disabled={busy}
              onChange={(e) => setAmount(e.target.value)}
            />
          </Field>
          <Button type="submit" variant="primary" size="sm" disabled={busy || !other}>Save</Button>
          <Button size="sm" disabled={busy} onClick={() => setEditing(null)}>Cancel</Button>
        </form>
      )}
    </div>
  );
};
