import { useCallback, useState } from "react";
import type { components } from "../../../api/schema";
import { errorText, postJson } from "./bankShared";

type Done = components["schemas"]["BankDoneResponse"];
export type Decision = components["schemas"]["BankDecisionRequest"];
type RecurringFields = components["schemas"]["RecurringAnswerRequest"];
export type RecurringAnswer = Pick<RecurringFields, "txn_id" | "kind"> & Partial<RecurringFields>;

interface Notice {
  text: string;
  undo: string | null;
  failed?: boolean;
}

/** Saves what a person decides about payments, and can take the last one back. */
export function useDecisions(onChanged: () => void) {
  const [notice, setNotice] = useState<Notice | null>(null);
  const [busy, setBusy] = useState(false);
  const send = useCallback(
    async (url: string, body: unknown, said: (done: Done) => string): Promise<boolean> => {
      setBusy(true);
      try {
        const done = await postJson<Done>(url, body);
        setNotice({ text: said(done), undo: done.undo ?? null });
        onChanged();
        return true;
      } catch (err) {
        setNotice({ text: errorText(err), undo: null, failed: true });
        return false;
      } finally {
        setBusy(false);
      }
    },
    [onChanged]
  );
  return {
    notice,
    busy,
    dismiss: () => setNotice(null),
    file: (decision: Decision, label: string) =>
      send("/api/bank/decisions", decision, (d) => `${d.changed === 1 ? "1 payment" : `${d.changed} payments`}: ${label}.`),
    answerLoan: (txnId: number, isLoan: boolean) =>
      send("/api/bank/loans", { txn_id: txnId, is_loan: isLoan }, () => (isLoan ? "Saved as a loan." : "Not a loan.")),
    answerRecurring: (answer: RecurringAnswer, said: string) => send("/api/bank/recurring", answer, () => said),
    undo: (token: string) => send("/api/bank/undo", { token }, () => "Undone."),
  };
}

export type Decisions = ReturnType<typeof useDecisions>;
