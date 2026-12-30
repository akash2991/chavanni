import React, { useState } from "react";
import { Badge, Button, Checkbox, Field, Select } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { FigureCard } from "../FigureCard";
import { monthLabel, Rupees } from "../bank/bankShared";
import { count, digitsHidden } from "../bank/bankText";
import type { Decisions } from "../bank/useDecisions";
import { EVERY, per, type Every } from "../recurring/recurringText";
import { PaperDetails, PaperMarks, PaperMoney } from "./Paper";
import { policyName, type InsuranceType, type Policy, TYPES } from "./insuranceText";

/** What is in doubt about a policy; "" when nothing is. */
function markOf(p: Policy): string {
  if (p.state === "maybe") return "Not counted: too few payments to be sure";
  if (p.state === "not_seen") return "Not counted: no longer seen in the bank";
  if (p.state === "ended") return "";
  return p.standing === "no_statement" ? "Newer statement needed" : "";
}

/** A person gives only the month, so the next one is known no better. */
const nextText = (p: Policy, next: string) => p.due_exact ? formatDayMonth(next) : `about ${p.said_month ? monthLabel(next.slice(0, 7)) : formatDayMonth(next)}`;

/** Tells premiums apart that two policies were joined from, or takes that back. */
const Separate: React.FC<{ policy: Policy; name: string; privacy: boolean; decisions: Decisions }> = ({ policy: p, name, privacy, decisions }) => {
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<number[]>([]);
  const paid = p.payments.flatMap((x) => (x.txn_id === null ? [] : [{ ...x, id: x.txn_id }]));
  if (!open) {
    return (
      <div className="flex flex-wrap gap-2">
        {paid.length > 1 && <Button size="sm" variant="ghost" aria-label={`Two policies? ${name}`} onClick={() => setOpen(true)}>Two policies?</Button>}
        {p.separated && (
          <Button
            size="sm" variant="ghost" disabled={decisions.busy} aria-label={`No longer separate: ${name}`}
            onClick={() => void decisions.separatePolicies([paid[0].id], true, "No longer kept separate.")}
          >
            No longer separate
          </Button>
        )}
      </div>
    );
  }
  return (
    <fieldset className="space-y-2">
      <legend>Choose the premiums that belong to another policy.</legend>
      {paid.map((x) => (
        <Checkbox
          key={x.id}
          checked={chosen.includes(x.id)}
          onCheckedChange={(on) => setChosen(on ? [...chosen, x.id] : chosen.filter((i) => i !== x.id))}
          label={<>{formatDayMonth(x.day)} · {x.owner_label} · <Rupees value={x.amount} privacy={privacy} /></>}
        />
      ))}
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm" disabled={decisions.busy || chosen.length === 0 || chosen.length === paid.length}
          onClick={() => void decisions.separatePolicies(chosen, false, "Kept as two policies, here and in Recurring.")}
        >
          Make them another policy
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
      </div>
    </fieldset>
  );
};

const Details: React.FC<{ policy: Policy; id: number; privacy: boolean; decisions: Decisions }> = ({ policy: p, id, privacy, decisions }) => {
  const name = policyName(p, privacy);
  const byHand = id < 0;
  const [every, setEvery] = useState<Every>((p.every as Every | null) ?? "yearly");
  return (
    <div className="space-y-3 border-t border-rule pt-2 text-sm">
      <ul className="max-h-56 space-y-1 overflow-y-auto" tabIndex={0} aria-label={`Premiums: ${name}`}>
        {p.payments.map((x) => (
          <li key={x.txn_id ?? `hand-${x.premium_id}`} className="flex justify-between gap-3">
            <span className="min-w-0 text-ink-muted">
              {formatDayMonth(x.day)} · {x.owner_label}
              {x.account ? `, ${digitsHidden(x.account, privacy)}` : ", entered by hand"}
            </span>
            <span className="shrink-0 tabular-nums"><Rupees value={x.amount} privacy={privacy} /></span>
          </li>
        ))}
      </ul>
      {byHand ? (
        <p className="text-ink-muted">To change it, remove it under “Entered by hand” and add it again.</p>
      ) : (
        <div className="grid grid-cols-1 items-end gap-2 sm:grid-cols-2">
          {!p.paper && <Field label="Type">
            <Select<InsuranceType | "">
              label={`Type: ${name}`}
              size="sm"
              value={p.type ?? ""}
              disabled={decisions.busy}
              onValueChange={(type) => type && void decisions.answerInsurance({ txn_id: id, type }, "Type saved for this policy.")}
              options={[...(p.type ? [] : [{ value: "" as const, label: "Choose" }]), ...TYPES]}
            />
          </Field>}
          {p.state === "ended" || (
            <Field label="How often">
              <Select<Every>
                label={`How often: ${name}`}
                size="sm"
                value={every}
                disabled={decisions.busy}
                onValueChange={(next) => {
                  setEvery(next);
                  void decisions.answerRecurring({ txn_id: id, kind: "insurance", every: next }, "Counted, here and in Recurring.");
                }}
                options={EVERY.filter((e) => e.value !== "irregular")}
              />
            </Field>
          )}
          {p.state === "maybe" && (
            <Button size="sm" disabled={decisions.busy} onClick={() => void decisions.answerRecurring({ txn_id: id, kind: "insurance", every }, "Counted, here and in Recurring.")}>
              Yes, count it
            </Button>
          )}
        </div>
      )}
      {!byHand && !p.paper && <Separate policy={p} name={name} privacy={privacy} decisions={decisions} />}
    </div>
  );
};

const PolicyCard: React.FC<{ policy: Policy; privacy: boolean; decisions: Decisions }> = ({ policy: p, privacy, decisions }) => {
  const [open, setOpen] = useState(false);
  const name = policyName(p, privacy);
  const mark = markOf(p);
  const ended = p.state === "ended";
  const button = open ? "Hide details" : p.payments.length ? `Details · ${count(p.payments.length, "premium")}` : "Details";
  const paidBy = p.paper && p.paper.insured_id !== p.owner_id;
  const alsoCovers = p.paper?.also_covers.map((c) => c.label).join(", ");
  const papersOnly = p.state === "paper";
  const person = p.paper?.insured_label ?? p.owner_label;
  const about = papersOnly ? p.paper?.premium?.every === "once" || !p.paper?.premium ? "" : per(p.paper.premium.every as Every)
    : p.state === "once" ? "paid once" : ended || !p.every ? "last paid" : per(p.every as Every);
  return (
    <FigureCard
      label={`${name}, ${person}`}
      title={<span className="break-words [overflow-wrap:anywhere] text-ink">{name}</span>}
      action={<span className="text-xs">{person}{alsoCovers && `, also covers ${alsoCovers}`}{paidBy && !papersOnly && `, paid by ${p.owner_label}`}</span>}
      figure={
        <>
          <p>
            <span className="text-2xl font-semibold tabular-nums"><Rupees value={papersOnly ? p.paper?.premium?.amount ?? null : ended ? p.last_amount : p.amount} privacy={privacy} whole /></span>{" "}
            <span className="text-sm text-ink-muted">{about}</span>
          </p>
          {!ended && p.yearly && p.every !== "yearly" && (
            <p className="text-sm"><Rupees value={p.yearly} privacy={privacy} whole /> a year</p>
          )}
        </>
      }
    >
      {papersOnly ? <p className="text-sm text-ink-muted">Known from its papers. No premium in the bank is linked to it.</p> : <p className="text-sm text-ink-muted">
        {p.said_month ? `Paid ${monthLabel(p.said_month)}, as you said` : `Paid ${formatDayMonth(p.last_paid ?? "")}`}
        {!ended && p.state !== "once" && !p.due_unseen && <> · next {p.next_expected ? nextText(p, p.next_expected) : "—"}</>}
      </p>}
      {p.standing === "unseen" && <p className="text-sm text-ink-muted">Last seen in the bank {formatDayMonth(p.last_paid ?? "")}{!p.said_month && ". You said it is still paid"}.</p>}
      {p.due_unseen && <p className="text-sm">{p.paper?.finished === "last_unseen" ? "The last premium was due" : "Due"} {!p.due_exact && "about "}{formatDayMonth(p.due_unseen)}, no payment found.</p>}
      {p.paper && <PaperMarks paper={p.paper} />}
      {p.paper && <PaperMoney paper={p.paper} privacy={privacy} />}
      {mark && <p><Badge tone="warning">{mark}</Badge></p>}
      {p.estimated && !ended && (
        <p className="text-sm text-ink-muted">
          Estimated without the 18% GST. The last payment was <Rupees value={p.last_amount} privacy={privacy} whole />.
        </p>
      )}
      <Button variant="link" size="sm" aria-expanded={open} aria-label={`${button}: ${name}, ${person}${p.last_paid ? `, paid ${formatDayMonth(p.last_paid)}` : ""}`} onClick={() => setOpen(!open)}>
        {button}
      </Button>
      {open && p.paper && <PaperDetails paper={p.paper} privacy={privacy} />}
      {open && p.id !== null && <Details policy={p} id={p.id} privacy={privacy} decisions={decisions} />}
    </FigureCard>
  );
};

/** The policies of one type: those that go on, then the ended ones on request. */
export const Policies: React.FC<{ name: string; policies: Policy[]; privacy: boolean; decisions: Decisions }> = ({
  name, policies, privacy, decisions,
}) => {
  const [all, setAll] = useState(false);
  // One with papers stays in sight after it ended: what came of it is worth seeing.
  const going = policies.filter((p) => p.state !== "ended" || p.paper);
  const ended = policies.length - going.length;
  const button = all ? "Hide ended" : `Show ${ended} that ended or weren't paid again`;
  return (
    <>
      <div className="grid grid-cols-1 items-start gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {(all ? policies : going).map((p) => <PolicyCard key={p.paper ? `paper-${p.paper.id}` : p.id} policy={p} privacy={privacy} decisions={decisions} />)}
      </div>
      {ended > 0 && (
        <Button size="sm" variant="ghost" aria-expanded={all} aria-label={`${button}: ${name}`} onClick={() => setAll(!all)}>
          {button}
        </Button>
      )}
    </>
  );
};
