import React, { useState } from "react";
import { Badge, Button, Card } from "../../../components/ui";
import { formatDayMonth, todayIst } from "../../../lib/istDate";
import { RecordLine, Rupees } from "../bank/bankShared";
import { digitsHidden, HIDDEN, payeeText } from "../bank/bankText";
import type { Decisions } from "../bank/useDecisions";
import { ClaimForm } from "./ClaimForm";
import { type Claim, type ClaimFields, type Insurance, STATUSES, typeLabel } from "./insuranceText";

type Payment = Claim["payments"][number];
type Common = { people: Insurance["people"]; privacy: boolean; decisions: Decisions };

const fieldsOf = (c: Claim): ClaimFields & { payments: number[] } => ({
  id: c.id, pan_id: c.owner_id, type: c.type, insurer: c.insurer, about: c.about, day: c.day, amount: c.amount, status: c.status,
  payments: c.payments.flatMap((p) => p.txn_id ?? []),
});

const Figure: React.FC<{ label: string; value: string | null; privacy: boolean }> = ({ label, value, privacy }) => (
  <div>
    <dt className="text-xs text-ink-muted">{label}</dt>
    <dd className="font-semibold tabular-nums"><Rupees value={value} privacy={privacy} /></dd>
  </div>
);

const Linkable: React.FC<{ payments: Payment[]; action: string; privacy: boolean; busy: boolean; onPress: (p: Payment) => void }> = ({
  payments, action, privacy, busy, onPress,
}) => (
  <ul className="space-y-1">
    {payments.map((p) => (
      <li key={p.txn_id} className="grid items-center gap-1 sm:grid-cols-[minmax(0,1fr)_auto] sm:gap-4">
        <RecordLine day={p.day} text={p.owner_label} detail={digitsHidden(p.account, privacy)} amount={p.amount} privacy={privacy} />
        <Button size="sm" disabled={busy} aria-label={`${action}: ${p.owner_label}, ${formatDayMonth(p.day)}`} onClick={() => onPress(p)}>{action}</Button>
      </li>
    ))}
  </ul>
);

const ClaimItem: React.FC<{ claim: Claim } & Common> = ({ claim: c, people, privacy, decisions }) => {
  const [mode, setMode] = useState<"" | "change" | "remove">("");
  const about = privacy ? HIDDEN : c.about;
  const name = `${about}, ${formatDayMonth(c.day)}`;
  const fields = fieldsOf(c);
  const link = (payments: number[], said: string) => void decisions.saveClaim({ ...fields, payments }, said);
  if (mode === "change") {
    return (
      <li className="border-t border-rule py-3 first:border-t-0">
        <ClaimForm start={fields} people={people} decisions={decisions} onClose={() => setMode("")} />
      </li>
    );
  }
  return (
    <li className="space-y-2 border-t border-rule py-3 first:border-t-0">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="break-words font-semibold [overflow-wrap:anywhere]">{about}</div>
          <div className="text-ink-muted">{c.owner_label} · {payeeText(c.insurer, privacy)} · {typeLabel(c.type)} · {formatDayMonth(c.day)}</div>
        </div>
        <Badge>{STATUSES.find((s) => s.value === c.status)?.label}</Badge>
      </div>
      <dl className="flex flex-wrap gap-x-8 gap-y-1">
        <Figure label="Claimed" value={c.amount} privacy={privacy} />
        <Figure label="Received" value={c.received} privacy={privacy} />
        {(c.status === "sent" || c.status === "part_paid") && <Figure label="Still waiting" value={c.waiting} privacy={privacy} />}
        {Number(c.less) > 0 && <Figure label="Less than claimed" value={c.less} privacy={privacy} />}
      </dl>
      {c.payments.length > 0 && (
        <Linkable
          payments={c.payments} action="Unlink" privacy={privacy} busy={decisions.busy}
          onPress={(p) => link(fields.payments.filter((i) => i !== p.txn_id), "Unlinked. The payment stays in the bank.")}
        />
      )}
      {c.status === "paid" && c.payments.length === 0 && <p className="text-ink-muted">Received is — until its bank payment is linked.</p>}
      {c.suggested.length > 0 && (
        <div className="space-y-1">
          <p className="text-ink-muted">May belong to this claim. Not counted until you link it.</p>
          <Linkable
            payments={c.suggested} action="Link" privacy={privacy} busy={decisions.busy}
            onPress={(p) => link([...fields.payments, p.txn_id!], "Linked. Change where the claim stands if this settles it.")}
          />
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {mode === "remove" ? (
          <>
            <Button size="sm" disabled={decisions.busy} aria-label={`Yes, remove ${name}`} onClick={() => void decisions.removeClaim(c.id)}>Yes, remove</Button>
            <Button size="sm" variant="ghost" onClick={() => setMode("")}>Keep</Button>
          </>
        ) : (
          <>
            <Button size="sm" variant="ghost" aria-label={`Change ${name}`} disabled={privacy} onClick={() => setMode("change")}>Change</Button>
            <Button size="sm" variant="ghost" aria-label={`Remove ${name}`} onClick={() => setMode("remove")}>Remove</Button>
          </>
        )}
      </div>
    </li>
  );
};

/** Claims a person recorded, with what was claimed, what came, and what is still awaited. */
export const Claims: React.FC<{ claims: Claim[]; owner: string } & Common> = ({ claims, owner, ...common }) => {
  const [adding, setAdding] = useState(false);
  const { people, decisions } = common;
  return (
    <section aria-label="Claims" className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Claims</h2>
      <Card className="space-y-3 p-4 text-sm">
        {claims.length === 0 ? (
          <p className="text-ink-muted">No claim recorded here. Record one to see what is still to come. What insurers paid is under Payments.</p>
        ) : (
          <ul>{claims.map((c) => <ClaimItem key={c.id} claim={c} {...common} />)}</ul>
        )}
        {adding ? (
          <ClaimForm
            start={{
              pan_id: people.some((p) => p.pan_id === owner) ? owner : people[0].pan_id,
              type: null, insurer: "", about: "", day: todayIst(), amount: null, status: "sent", payments: [],
            }}
            people={people} decisions={decisions} onClose={() => setAdding(false)}
          />
        ) : (
          people.length > 0 && <Button size="sm" onClick={() => setAdding(true)}>Record a claim</Button>
        )}
      </Card>
    </section>
  );
};
