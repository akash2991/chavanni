import React, { useState } from "react";
import { Checkbox, Select } from "../../../components/ui";
import type { BankOverview } from "./bankText";
import type { Decisions } from "./useDecisions";

const MEMBER = "member:";
const AUTOMATIC = "automatic";

/** Choosing a category files the payments at once; "always" also files the payee's others. */
export const CategoryPicker: React.FC<{
  data: BankOverview;
  txnIds: number[];
  direction: "in" | "out";
  /** The bank names who was paid, so a rule can be made for them. */
  hasPayee: boolean;
  /** Names the list for screen readers. */
  label: string;
  /** What "always" would do, in words. */
  alwaysNote?: string;
  /** Where the category comes from now, when it can be put back to automatic. */
  source?: "user" | "rule";
  decisions: Decisions;
  onFiled?: () => void;
}> = ({ data, txnIds, direction, hasPayee, label, alwaysNote, source, decisions, onFiled }) => {
  const [always, setAlways] = useState(false);
  const options = [
    ...(source ? [{ value: AUTOMATIC, label: source === "rule" ? "Automatic: forget the rule for this payee" : "Automatic" }] : []),
    ...data.categories
      .filter((c) => c.key !== "needs_review" && (c.direction === direction || c.direction === "both"))
      .map((c) => ({ value: c.key, label: c.label })),
    ...(hasPayee
      ? data.owners.map((o) => ({ value: MEMBER + o.id, label: `Family member: ${o.label}`, hint: "Always, both ways" }))
      : []),
  ];
  const choose = async (value: string) => {
    const said = options.find((o) => o.value === value)?.label ?? value;
    const saved = await decisions.file(
      value === AUTOMATIC
        ? { txn_ids: txnIds, category: null, always: source === "rule" }
        : value.startsWith(MEMBER)
        ? { txn_ids: txnIds, member: value.slice(MEMBER.length), always: true }
        : { txn_ids: txnIds, category: value, always },
      said
    );
    if (saved) onFiled?.();
  };
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <Select
        label={label}
        className="w-full sm:w-56"
        value=""
        placeholder="Choose a category"
        disabled={decisions.busy}
        onValueChange={(value) => void choose(value)}
        options={options}
      />
      {hasPayee && (
        <Checkbox
          className="min-h-7"
          checked={always}
          onCheckedChange={setAlways}
          label="Always do this for this payee"
          description={alwaysNote}
        />
      )}
    </div>
  );
};
