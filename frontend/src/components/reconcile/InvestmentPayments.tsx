import React, { useState } from "react";
import type { components } from "../../api/schema";
import { useLoaded } from "../../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { EmptyState } from "../common/EmptyState";
import { LoadError } from "../common/LoadError";
import { Badge, Button, Callout, Card, Checkbox, SegmentedControl, Select } from "../ui";
import { errorText, monthLabel, postJson, RecordLine, Rupees } from "../bank/bankShared";

type Reconcile = components["schemas"]["BankReconcileResponse"];
type Item = components["schemas"]["BankItemDto"];
type Loop = components["schemas"]["BankProviderLoopDto"];
type Status = Item["status"];
type Show = "open" | "matched" | "not_checkable";

const STATUS: Record<Status, { label: string; tone: "gain" | "warning" | "neutral" }> = {
  matched: { label: "Matched", tone: "gain" },
  matched_family: { label: "Matched, paid by another member", tone: "gain" },
  ambiguous: { label: "Ambiguous", tone: "warning" },
  no_payment: { label: "Investment with no bank payment", tone: "warning" },
  no_investment: { label: "Bank payment with no investment", tone: "warning" },
  not_checkable: { label: "Not checkable", tone: "neutral" },
};

const STATE: Record<Loop["state"], { label: string; tone: "gain" | "warning" | "neutral" }> = {
  closed: { label: "Closed", tone: "gain" },
  open: { label: "Open", tone: "warning" },
  partly_checked: { label: "Statement missing", tone: "neutral" },
};

const LoopCard: React.FC<{ loop: Loop; privacy: boolean }> = ({ loop, privacy }) => {
  const unchecked = loop.counts.not_checkable > 0 && Object.values(loop.counts).filter(Boolean).length === 1;
  const counts = (Object.keys(STATUS) as Status[]).filter((s) => loop.counts[s] > 0);
  return (
    <li className="border-t border-rule px-4 py-2.5 first:border-t-0">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold">
          {loop.owner_label} · {loop.provider} · {loop.direction === "out" ? "invested" : "received"} ·
          FY {loop.fy}
        </span>
        <Badge tone={STATE[loop.state].tone}>{STATE[loop.state].label}</Badge>
      </div>
      <dl className="mt-1 grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
        <div>
          <dt className="text-ink-muted">Your records</dt>
          <dd>
            <Rupees value={loop.recorded} privacy={privacy} />
          </dd>
        </div>
        <div>
          <dt className="text-ink-muted">Bank</dt>
          <dd>
            <Rupees value={unchecked ? null : loop.banked} privacy={privacy} />
            {Number(loop.bank_extra) > 0 && (
              <div className="text-xs text-ink-muted">
                + <Rupees value={loop.bank_extra} privacy={privacy} /> GST and TCS
              </div>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-ink-muted">Difference, where checkable</dt>
          <dd>
            <Rupees value={unchecked ? null : loop.difference} privacy={privacy} />
          </dd>
        </div>
        <div>
          <dt className="text-ink-muted">Checkable</dt>
          <dd>{loop.checkable_pct === null ? "—" : `${loop.checkable_pct}%`}</dd>
        </div>
      </dl>
      <div className="mt-1 text-xs text-ink-muted">
        {counts.map((s) => `${STATUS[s].label}: ${loop.counts[s]}`).join(" · ")}
      </div>
    </li>
  );
};

const ItemCard: React.FC<{ item: Item; privacy: boolean; onChanged: () => void }> = ({
  item,
  privacy,
  onChanged,
}) => {
  const [picked, setPicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (txnIds: number[], movements: string[], linked: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await postJson("/api/bank/links", { txn_ids: txnIds, movements, linked });
      onChanged();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };
  const txnIds = item.payments.map((p) => p.txn_id);
  const keys = item.movements.map((m) => m.key);
  const matched = item.status === "matched" || item.status === "matched_family";
  const toggle = (id: string) =>
    setPicked((now) => (now.includes(id) ? now.filter((x) => x !== id) : [...now, id]));
  const link = () =>
    item.movements.length > 0
      ? send(picked.map(Number), keys, true)
      : send(txnIds, picked, true);
  const candidates = [
    ...item.candidate_payments.map((p) => ({
      id: String(p.txn_id),
      day: p.day,
      text: p.text,
      detail: `${p.owner_label}, ${p.account}`,
      amount: p.amount,
    })),
    ...item.candidate_movements.map((m) => ({
      id: m.key,
      day: m.day,
      text: m.name,
      detail: "",
      amount: m.amount,
    })),
  ];
  return (
    <li className="space-y-2 border-t border-rule px-4 py-3 text-sm first:border-t-0">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={STATUS[item.status].tone}>{STATUS[item.status].label}</Badge>
        <span className="font-semibold">
          {item.owner_label} · {item.provider}
        </span>
        {item.source === "user" && <span className="text-ink-muted">Linked by you</span>}
      </div>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <div className="min-w-0 space-y-1.5">
          <div className="text-xs font-semibold text-ink-muted">Your records</div>
          {item.movements.length === 0 && <div className="text-ink-muted">—</div>}
          {item.movements.map((m) => (
            <RecordLine key={m.key} day={m.day} text={m.name} amount={m.amount} privacy={privacy} />
          ))}
        </div>
        <div className="min-w-0 space-y-1.5">
          <div className="text-xs font-semibold text-ink-muted">Bank</div>
          {item.payments.length === 0 && <div className="text-ink-muted">—</div>}
          {item.payments.map((p) => (
            <RecordLine
              key={p.txn_id}
              day={p.day}
              text={p.text}
              detail={
                item.status === "matched_family"
                  ? `Paid from ${p.owner_label}'s account, ${p.account}`
                  : `${p.owner_label}, ${p.account}`
              }
              amount={p.amount}
              extra={p.extra}
              privacy={privacy}
            />
          ))}
        </div>
      </div>
      {item.why && <p className="text-ink-muted">{item.why}</p>}
      {matched && Number(item.difference) !== 0 && (
        <p className="text-warning">
          The amounts differ by <Rupees value={item.difference} privacy={privacy} />.
        </p>
      )}
      {candidates.length > 0 && (
        <fieldset className="space-y-1.5 rounded-box border border-rule p-2.5">
          <legend className="px-1 text-xs font-semibold text-ink-muted">Could belong to this</legend>
          {candidates.map((c) => (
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
          <Button size="sm" disabled={picked.length === 0 || busy} onClick={() => void link()}>
            Link chosen
          </Button>
        </fieldset>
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

const Missing: React.FC<{ rows: Reconcile["missing"]; privacy: boolean }> = ({ rows, privacy }) => (
  <Card as="section">
    <h2 className="px-4 pt-3 text-base font-semibold tracking-tight">Statements still needed</h2>
    <p className="px-4 pb-2 text-sm text-ink-muted">
      Import these to check the rest. Until then those items are neither right nor wrong.
    </p>
    <ul className="text-sm">
      {rows.map((m) => (
        <li
          key={`${m.owner_label}-${m.kind}-${m.sources.join()}-${m.start}`}
          className="flex items-start justify-between gap-3 border-t border-rule px-4 py-2"
        >
          <div className="min-w-0">
            <span className="font-semibold">{m.owner_label}</span>:{" "}
            {m.kind === "broker" ? `funds statement from ${m.sources.join(", ")}` : "bank statement"},{" "}
            {monthLabel(m.start)}
            {m.end !== m.start && ` to ${monthLabel(m.end)}`}
            {m.kind === "bank" && m.sources.length > 0 && (
              <div className="text-xs text-ink-muted">Banks seen so far: {m.sources.join(", ")}</div>
            )}
          </div>
          <div className="shrink-0 text-right">
            <Rupees value={m.amount} privacy={privacy} whole />
            <div className="text-xs text-ink-muted">
              {m.count} {m.count === 1 ? "item" : "items"}
            </div>
          </div>
        </li>
      ))}
    </ul>
  </Card>
);

const BrokerFunds: React.FC<{ rows: Reconcile["broker_funds"]; privacy: boolean }> = ({
  rows,
  privacy,
}) => (
  <Card as="section">
    <h2 className="px-4 pt-3 pb-2 text-base font-semibold tracking-tight">Share broker balance</h2>
    <ul>
      {rows.map((f) => (
        <li key={`${f.owner_label}-${f.broker}`} className="border-t border-rule px-4 py-2.5 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold">
              {f.owner_label} · {f.broker}
            </span>
            <Badge tone={f.closes ? "gain" : "loss"}>{f.closes ? "Balances" : "Doesn't balance"}</Badge>
          </div>
          <div className="text-ink-muted">
            {formatDayMonth(f.period_from)} to {formatDayMonth(f.period_to)}
          </div>
          <dl className="mt-1 grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4">
            {(
              [
                ["Opening", f.opening],
                ["Added", f.paid_in],
                ["Withdrawn", f.paid_out],
                ["Bought", f.purchases],
                ["Sold", f.sales],
                ["Charges", f.charges],
                ["Closing", f.closing],
              ] as const
            ).map(([name, value]) => (
              <div key={name}>
                <dt className="text-ink-muted">{name}</dt>
                <dd>
                  <Rupees value={value} privacy={privacy} />
                </dd>
              </div>
            ))}
          </dl>
          <p className="mt-1 text-ink-muted">
            {f.trade_gap === null ? (
              "Your records have no trades with this broker, so its trades aren't checked."
            ) : (
              <>
                Trades, bought less sold: the broker settled <Rupees value={f.settled} privacy={privacy} />,
                your records say <Rupees value={f.traded} privacy={privacy} />. The{" "}
                <Rupees value={f.trade_gap} privacy={privacy} /> between them should be taxes and charges on
                those trades, which a tradebook doesn&apos;t list.
              </>
            )}
          </p>
        </li>
      ))}
    </ul>
  </Card>
);

const Providers: React.FC<{
  rows: Reconcile["providers"];
  chosen: string;
  onChoose: (name: string) => void;
}> = ({ rows, chosen, onChoose }) => (
  <Card as="section">
    <h2 className="px-4 pt-3 pb-2 text-base font-semibold tracking-tight">Providers</h2>
    <ul>
      {rows.map((p) => (
        <li key={p.name} className="border-t border-rule">
          <button
            type="button"
            aria-pressed={p.name === chosen}
            onClick={() => onChoose(p.name === chosen ? "" : p.name)}
            className="flex w-full cursor-pointer flex-wrap items-center justify-between gap-x-3 gap-y-1 px-4 py-2.5 text-left hover:bg-surface-hover aria-pressed:bg-accent-soft"
          >
            <span className="font-semibold">{p.name}</span>
            <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-ink-muted">
              <span>
                {p.matched} matched · {p.open} open · {p.not_checkable} not checkable
              </span>
              <Badge tone={STATE[p.state].tone}>{STATE[p.state].label}</Badge>
            </span>
          </button>
        </li>
      ))}
    </ul>
  </Card>
);

/** Every investment against its bank payment, both ways: what closes, and what is still open. */
export const InvestmentPayments: React.FC<{
  initialOwner: string;
  privacy: boolean;
  onImportStatements: () => void;
}> = ({ initialOwner, privacy, onImportStatements }) => {
  const [owner, setOwner] = useState(initialOwner);
  const [fy, setFy] = useState("");
  const [provider, setProvider] = useState("");
  const [show, setShow] = useState<Show>("open");
  const [refreshToken, setRefreshToken] = useState(0);
  const qs = new URLSearchParams({ show });
  if (owner) qs.set("owner", owner);
  if (fy) qs.set("fy", fy);
  if (provider) qs.set("provider", provider);
  const { data, failed, retry } = useLoaded<Reconcile>(`/api/bank/reconcile?${qs}`, refreshToken);
  const [lastData, setLastData] = useState<Reconcile | null>(null);
  if (data && data !== lastData) setLastData(data);
  // The filters stay on screen while the figures for a new choice load.
  const shell = data ?? lastData;
  if (failed) {
    return <LoadError title="The comparison couldn't be loaded" message={failed} onRetry={retry} />;
  }
  if (!shell) return <Card className="h-64 animate-pulse" aria-busy="true" />;
  if (!shell.has_statements) {
    return (
      <EmptyState
        title="No bank statements yet"
        action={
          <Button variant="primary" onClick={onImportStatements}>
            Import bank statements
          </Button>
        }
      >
        Add your bank statements to check every investment and withdrawal against its payment. Nothing has
        been checked yet, so no result is good or bad.
      </EmptyState>
    );
  }
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Select
          label="Person"
          className="sm:w-48"
          value={owner}
          onValueChange={setOwner}
          options={[
            { value: "", label: "Whole family" },
            ...shell.owners.map((o) => ({ value: o.id, label: o.label })),
          ]}
        />
        <Select
          label="Financial year"
          className="sm:w-48"
          value={fy}
          onValueChange={setFy}
          options={[
            { value: "", label: "All years" },
            ...shell.years.map((y) => ({ value: y, label: `FY ${y}` })),
          ]}
        />
        <Select
          label="Provider"
          className="sm:w-56"
          value={provider}
          onValueChange={setProvider}
          options={[
            { value: "", label: "All providers" },
            ...shell.providers.map((p) => ({ value: p.name, label: p.name })),
            ...(provider && !shell.providers.some((p) => p.name === provider)
              ? [{ value: provider, label: provider }]
              : []),
          ]}
        />
      </div>
      {!data && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {data && (
        <>
          {data.problems.length > 0 && (
            <Callout tone="error" title="US deposits aren't compared: the saved list has a problem">
              {data.problems.join(" ")}
            </Callout>
          )}
          {data.providers.length > 0 && (
            <Providers rows={data.providers} chosen={provider} onChoose={setProvider} />
          )}
          <Card as="section">
            <div className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3">
              <h2 className="text-base font-semibold tracking-tight">Items</h2>
              <SegmentedControl<Show>
                label="Show items"
                value={show}
                onValueChange={setShow}
                items={[
                  { value: "open", label: "Open" },
                  { value: "matched", label: "Matched" },
                  { value: "not_checkable", label: "Not checkable" },
                ]}
              />
            </div>
            <p className="px-4 pb-2 text-sm text-ink-muted">
              Largest first.{" "}
              {data.item_count > data.items.length
                ? `Showing ${data.items.length} of ${data.item_count}; choose a person or year to see the rest.`
                : `${data.item_count} ${data.item_count === 1 ? "item" : "items"}.`}
            </p>
            {data.items.length > 0 ? (
              <ul className="max-h-[70vh] overflow-y-auto" tabIndex={0} aria-label="Items">
                {data.items.map((item) => (
                  <ItemCard
                    key={`${item.movements[0]?.key ?? ""}-${item.payments[0]?.txn_id ?? ""}-${item.owner_id}`}
                    item={item}
                    privacy={privacy}
                    onChanged={() => setRefreshToken((n) => n + 1)}
                  />
                ))}
              </ul>
            ) : (
              <p className="border-t border-rule px-4 py-3 text-ink-muted">Nothing here.</p>
            )}
          </Card>
          {data.missing.length > 0 && <Missing rows={data.missing} privacy={privacy} />}
          <Card as="section">
            <h2 className="px-4 pt-3 text-base font-semibold tracking-tight">By person and year</h2>
            <p className="px-4 pb-2 text-sm text-ink-muted">
              Closed means every item is matched and the difference is ₹0.
            </p>
            <ul className="max-h-[70vh] overflow-y-auto" tabIndex={0} aria-label="By person and year">
              {data.loops.map((loop) => (
                <LoopCard
                  key={`${loop.owner_id}-${loop.fy}-${loop.provider}-${loop.direction}`}
                  loop={loop}
                  privacy={privacy}
                />
              ))}
            </ul>
          </Card>
          <Card as="section" className="p-4">
            <h2 className="text-base font-semibold tracking-tight">Family transfers</h2>
            <p className="text-sm text-ink-muted">
              Both sides found: {data.family.both_sides_count} (
              <Rupees value={data.family.both_sides_amount} privacy={privacy} whole />
              ). Other side not seen: {data.family.one_side_count} (
              <Rupees value={data.family.one_side_amount} privacy={privacy} whole />
              ).
            </p>
          </Card>
          {data.broker_funds.length > 0 && <BrokerFunds rows={data.broker_funds} privacy={privacy} />}
        </>
      )}
    </div>
  );
};
