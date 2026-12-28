import React, { useState } from "react";
import { Button, Field, Input, Select } from "../../../components/ui";
import { todayIst } from "../../../lib/istDate";
import type { Decisions } from "../bank/useDecisions";
import { typedNumber } from "../loans/saving";
import { type ClaimFields, type ClaimStatus, type Insurance, type InsuranceType, STATUSES, TYPES } from "./insuranceText";

/** `type` is null until a person says it. */
type Start = Omit<ClaimFields, "type"> & { type: InsuranceType | null };

/** Record a claim, or change one. `start` keeps its id and the payments linked to it. */
export const ClaimForm: React.FC<{
  start: Start;
  people: Insurance["people"];
  decisions: Decisions;
  onClose: () => void;
}> = ({ start, people, decisions, onClose }) => {
  const [claim, setClaim] = useState(start);
  const set = (part: Partial<Start>) => setClaim((c) => ({ ...c, ...part }));
  const title = start.id ? "Change the claim" : "Record a claim";
  return (
    <form
      aria-label={title}
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        const { type } = claim;
        if (type === null) return;
        const amount = typedNumber(String(claim.amount ?? ""));
        void decisions.saveClaim({ ...claim, type, amount: amount || null }, "Claim saved.").then((saved) => saved && onClose());
      }}
    >
      <div className="grid grid-cols-1 items-end gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Person">
          <Select label="Person" value={claim.pan_id} onValueChange={(pan_id) => set({ pan_id })} options={people.map((p) => ({ value: p.pan_id, label: p.label }))} />
        </Field>
        <Field label="Insurance"><Select<InsuranceType | ""> label="Insurance" value={claim.type ?? ""} onValueChange={(type) => type && set({ type })} options={[...(claim.type ? [] : [{ value: "" as const, label: "Choose a type" }]), ...TYPES]} /></Field>
        <Field label="Insurer"><Input required maxLength={80} autoComplete="off" value={claim.insurer} onChange={(e) => set({ insurer: e.target.value })} /></Field>
        <Field label="What it was for"><Input required autoFocus maxLength={200} autoComplete="off" value={claim.about} onChange={(e) => set({ about: e.target.value })} /></Field>
        <Field label="Claimed on"><Input required type="date" max={todayIst()} value={claim.day} onChange={(e) => set({ day: e.target.value })} /></Field>
        <Field label="Amount claimed (₹), if known"><Input inputMode="decimal" autoComplete="off" value={claim.amount ?? ""} onChange={(e) => set({ amount: e.target.value })} /></Field>
        <Field label="Where it stands"><Select<ClaimStatus> label="Where it stands" value={claim.status} onValueChange={(status) => set({ status })} options={STATUSES} /></Field>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" size="sm" disabled={claim.type === null} loading={decisions.busy}>Save</Button>
        <Button size="sm" disabled={decisions.busy} onClick={onClose}>Cancel</Button>
      </div>
    </form>
  );
};
