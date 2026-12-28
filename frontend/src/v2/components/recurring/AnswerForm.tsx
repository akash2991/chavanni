import React, { useState } from "react";
import { Button, Field, Select } from "../../../components/ui";
import type { Decisions } from "../bank/useDecisions";
import { EVERY, GROUPS, groupLabel, type Every, type Group } from "./recurringText";

/** What a payment is for and how often it comes. The answer holds for the whole series. */
export const AnswerForm: React.FC<{
  txnId: number;
  group?: Group;
  every?: Every;
  decisions: Decisions;
  /** Offered for something that is counted now. */
  canStop?: boolean;
  onDone?: () => void;
}> = ({ txnId, group: first = "other", every: often = "monthly", decisions, canStop = false, onDone }) => {
  const [group, setGroup] = useState<Group>(first);
  const [every, setEvery] = useState<Every>(often);
  const answer = async (kind: Group | "not_recurring") => {
    const no = kind === "not_recurring";
    const saved = await decisions.answerRecurring(
      { txn_id: txnId, kind, every: no ? null : every },
      no ? "Not counted as recurring." : `Counted under ${groupLabel(kind)}.`
    );
    if (saved) onDone?.();
  };
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <Field label="What it is">
          <Select<Group> value={group} onValueChange={setGroup} options={GROUPS} size="sm" />
        </Field>
        <Field label="How often">
          <Select<Every> value={every} onValueChange={setEvery} options={EVERY} size="sm" />
        </Field>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" loading={decisions.busy} onClick={() => void answer(group)}>
          Save
        </Button>
        {canStop && (
          <Button size="sm" variant="ghost" disabled={decisions.busy} onClick={() => void answer("not_recurring")}>
            Not recurring
          </Button>
        )}
      </div>
    </div>
  );
};
