import React, { useState } from "react";
import { monthLabel, Rupees } from "../../../components/bank/bankShared";
import { Badge, Button, Card } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { count } from "../bank/bankText";
import { Pager } from "../Pager";
import { Fold, useFirst } from "./Fold";
import { STATE, STATUS, type Item, type Loop, type Reconcile } from "./reconcileText";

const LOOPS_PAGE = 10;

const LoopCard: React.FC<{ loop: Loop; privacy: boolean }> = ({ loop, privacy }) => {
  const unchecked = loop.counts.not_checkable > 0 && Object.values(loop.counts).filter(Boolean).length === 1;
  const counts = (Object.keys(STATUS) as Item["status"][]).filter((s) => loop.counts[s] > 0);
  return (
    <li className="border-t border-rule px-3 py-2.5 first:border-t-0 sm:px-4">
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

/** How each person's year with one provider adds up. */
export const Loops: React.FC<{ loops: Loop[]; privacy: boolean }> = ({ loops, privacy }) => {
  const [offset, setOffset] = useState(0);
  const at = offset < loops.length ? offset : 0;
  return (
    <>
      <ul aria-label="By person and year">
        {loops.slice(at, at + LOOPS_PAGE).map((loop) => (
          <LoopCard key={`${loop.owner_id}-${loop.fy}-${loop.provider}-${loop.direction}`} loop={loop} privacy={privacy} />
        ))}
      </ul>
      {loops.length > LOOPS_PAGE && (
        <div className="border-t border-rule px-3 py-2 sm:px-4">
          <Pager label="Pages of person and year" offset={at} size={LOOPS_PAGE} total={loops.length} onOffset={setOffset} />
        </div>
      )}
    </>
  );
};

/** Statements that would let the rest be checked, largest amount first. */
export const Missing: React.FC<{ rows: Reconcile["missing"]; privacy: boolean }> = ({ rows, privacy }) => {
  const { shown, more, showAll } = useFirst(rows, 5);
  return (
    <section className="min-w-0 space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Statements still needed</h2>
      <Card>
        <ul className="text-sm">
          {shown.map((m) => (
            <li
              key={`${m.owner_label}-${m.kind}-${m.sources.join()}-${m.start}`}
              className="flex items-start justify-between gap-3 border-t border-rule px-3 py-2 first:border-t-0 sm:px-4"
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
                <div className="text-xs text-ink-muted">{count(m.count, "item")}</div>
              </div>
            </li>
          ))}
        </ul>
        {more && (
          <div className="border-t border-rule px-3 py-1 text-center">
            <Button variant="link" size="sm" aria-label={`${more}: statements still needed`} onClick={showAll}>
              {more}
            </Button>
          </div>
        )}
      </Card>
    </section>
  );
};

/** Each broker statement: does its own balance add up, and do its trades agree with your records? */
export const BrokerFunds: React.FC<{ rows: Reconcile["broker_funds"]; privacy: boolean }> = ({ rows, privacy }) => (
  <section className="min-w-0 space-y-2">
    <h2 className="text-lg font-semibold tracking-tight">Share broker balance</h2>
    <Card>
      {rows.map((f) => (
        <Fold
          key={`${f.owner_label}-${f.broker}`}
          title={`${f.owner_label} · ${f.broker}`}
          detail={`${formatDayMonth(f.period_from)} to ${formatDayMonth(f.period_to)}`}
          end={<Badge tone={f.closes ? "gain" : "loss"}>{f.closes ? "Balances" : "Doesn't balance"}</Badge>}
        >
          <div className="px-3 py-2.5 text-sm sm:px-4">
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
          </div>
        </Fold>
      ))}
    </Card>
  </section>
);
