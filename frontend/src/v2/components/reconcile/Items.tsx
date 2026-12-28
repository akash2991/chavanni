import React, { useState } from "react";
import { errorText, postJson, RecordLine, Rupees } from "../../../components/bank/bankShared";
import { LoadError } from "../../../components/common/LoadError";
import { Badge, Button, Callout, Checkbox } from "../../../components/ui";
import { useLoaded } from "../../../hooks/useLoaded";
import { formatDayMonth } from "../../../lib/istDate";
import { digitsHidden, payeeText } from "../bank/bankText";
import { Pager } from "../Pager";
import { STATUS, type Item, type Reconcile } from "./reconcileText";

const PAGE_SIZE = 10;

type Payment = Item["payments"][number];

const accountOf = (p: Payment, privacy: boolean) => `${p.owner_label}, ${digitsHidden(p.account, privacy)}`;

/** The records or payments that could belong to an open item, to tick and link. */
const Candidates: React.FC<{ item: Item; privacy: boolean; busy: boolean; onLink: (picked: string[]) => void }> = ({
  item, privacy, busy, onLink,
}) => {
  const [picked, setPicked] = useState<string[]>([]);
  const toggle = (id: string) =>
    setPicked((now) => (now.includes(id) ? now.filter((x) => x !== id) : [...now, id]));
  const rows = [
    ...item.candidate_payments.map((p) => ({
      id: String(p.txn_id), day: p.day, text: payeeText(p.text, privacy), detail: accountOf(p, privacy), amount: p.amount,
    })),
    ...item.candidate_movements.map((m) => ({ id: m.key, day: m.day, text: m.name, detail: "", amount: m.amount })),
  ];
  return (
    <details>
      <summary className="cursor-pointer py-1 text-accent">
        {rows.length} {rows.length === 1 ? "that could" : "that could each"} belong to this
      </summary>
      <fieldset className="space-y-1.5 rounded-box border border-rule p-2.5">
        <legend className="sr-only">Could belong to this</legend>
        {rows.map((c) => (
          <div key={c.id} className="flex items-start gap-2">
            <Checkbox
              label={<span className="sr-only">{`${c.text}, ${formatDayMonth(c.day)}`}</span>}
              checked={picked.includes(c.id)}
              onCheckedChange={() => toggle(c.id)}
            />
            <div className="min-w-0 flex-1">
              <RecordLine day={c.day} text={c.text} detail={c.detail} amount={c.amount} privacy={privacy} />
            </div>
          </div>
        ))}
        <Button size="sm" disabled={picked.length === 0 || busy} onClick={() => onLink(picked)}>
          Link chosen
        </Button>
      </fieldset>
    </details>
  );
};

const Side: React.FC<{ name: string; children: React.ReactNode }> = ({ name, children }) => (
  <div className="min-w-0 space-y-1.5">
    <div className="text-xs font-semibold text-ink-muted">{name}</div>
    {children}
  </div>
);

const ItemRow: React.FC<{ item: Item; inGroup: boolean; withReason: boolean; privacy: boolean; onChanged: () => void }> = ({
  item, inGroup, withReason, privacy, onChanged,
}) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const txnIds = item.payments.map((p) => p.txn_id);
  const keys = item.movements.map((m) => m.key);
  const matched = item.status === "matched" || item.status === "matched_family";
  const send = async (txns: number[], movements: string[], linked: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await postJson("/api/bank/links", { txn_ids: txns, movements, linked });
      onChanged();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };
  const records = item.movements.map((m) => (
    <RecordLine key={m.key} day={m.day} text={m.name} amount={m.amount} privacy={privacy} />
  ));
  const payments = item.payments.map((p) => (
    <RecordLine
      key={p.txn_id}
      day={p.day}
      text={payeeText(p.text, privacy)}
      detail={item.status === "matched_family" ? `Paid from ${accountOf(p, privacy)}` : accountOf(p, privacy)}
      amount={p.amount}
      extra={p.extra}
      privacy={privacy}
    />
  ));
  return (
    <li className="space-y-2 border-t border-rule px-3 py-2.5 text-sm first:border-t-0 sm:px-4">
      {!inGroup && (
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={STATUS[item.status].tone}>{STATUS[item.status].label}</Badge>
          <span className="font-semibold">
            {item.owner_label} · {item.provider}
          </span>
          {item.source === "user" && <span className="text-ink-muted">Linked by you</span>}
        </div>
      )}
      {records.length > 0 && payments.length > 0 ? (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 md:gap-6">
          <Side name="Your records">{records}</Side>
          <Side name="Bank">{payments}</Side>
        </div>
      ) : (
        <Side name={records.length > 0 ? "Your records" : "Bank"}>
          {records}
          {payments}
        </Side>
      )}
      {item.why && withReason && <p className="text-ink-muted">{item.why}</p>}
      {matched && Number(item.difference) !== 0 && (
        <p>
          The rupees differ by <Rupees value={item.difference.replace("-", "")} privacy={privacy} />.
        </p>
      )}
      {item.candidate_payments.length + item.candidate_movements.length > 0 && (
        <Candidates
          item={item}
          privacy={privacy}
          busy={busy}
          onLink={(picked) =>
            void (keys.length > 0 ? send(picked.map(Number), keys, true) : send(txnIds, picked, true))
          }
        />
      )}
      {matched && (
        <div className="flex flex-wrap gap-2">
          {item.source === "auto" && (
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => void send(txnIds, keys, true)}>
              Confirm
            </Button>
          )}
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => void send(txnIds, keys, false)}>
            Unlink
          </Button>
        </div>
      )}
      {error && <Callout tone="error">{error}</Callout>}
    </li>
  );
};

/** One page of items, for a group or a filter, loaded when it is opened. */
export const Items: React.FC<{
  label: string;
  query: Record<string, string>;
  /** Off where the heading above already says why these are open. */
  withReasons?: boolean;
  refreshToken: number;
  privacy: boolean;
  onChanged: () => void;
}> = ({ label, query, withReasons = true, refreshToken, privacy, onChanged }) => {
  const [page, setPage] = useState({ of: "", offset: 0 });
  const filter = new URLSearchParams(Object.entries(query).filter(([, value]) => value)).toString();
  // A new filter starts at the first page.
  const offset = page.of === filter ? page.offset : 0;
  const { data, failed, retry } = useLoaded<Reconcile>(
    `/api/bank/reconcile?${filter}&limit=${PAGE_SIZE}&offset=${offset}`,
    refreshToken
  );
  if (failed) return <LoadError title="These items couldn't be loaded" message={failed} onRetry={retry} />;
  if (!data) {
    return (
      <p role="status" className="px-4 py-3 text-sm text-ink-muted">
        Loading…
      </p>
    );
  }
  if (data.items.length === 0) return <p className="px-4 py-3 text-sm text-ink-muted">Nothing here.</p>;
  return (
    <>
      <ul aria-label={label}>
        {data.items.map((item) => (
          <ItemRow
            key={`${item.movements[0]?.key ?? ""}-${item.payments[0]?.txn_id ?? ""}`}
            item={item}
            inGroup={"group" in query}
            withReason={withReasons}
            privacy={privacy}
            onChanged={onChanged}
          />
        ))}
      </ul>
      {data.item_count > PAGE_SIZE && (
        <div className="border-t border-rule px-3 py-2 sm:px-4">
          <Pager
            label={`Pages of ${label}`}
            offset={offset}
            size={PAGE_SIZE}
            total={data.item_count}
            onOffset={(next) => setPage({ of: filter, offset: next })}
          />
        </div>
      )}
    </>
  );
};
