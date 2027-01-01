import { useCallback, useState } from "react";
import type { components } from "../../../api/schema";
import { count } from "./bankText";
import { errorText, postJson } from "./bankShared";

type Done = components["schemas"]["BankDoneResponse"];
export type Decision = components["schemas"]["BankDecisionRequest"];
export type RentRule = components["schemas"]["FamilyRentRuleRequest"];
export type RentRuleKey = components["schemas"]["FamilyRentRuleKey"];
type InsuranceFields = components["schemas"]["InsuranceAnswerRequest"];
export type InsuranceAnswer = Pick<InsuranceFields, "txn_id"> & Partial<InsuranceFields>;
type HandPremium = components["schemas"]["HandPremiumRequest"];
type FriendCash = components["schemas"]["FriendCashRequest"];
type PaymentNote = components["schemas"]["PaymentNoteRequest"];
type SplitPart = components["schemas"]["SplitPartRequest"];
type ClaimFields = components["schemas"]["ClaimRequest"];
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
    answerInsurance: (answer: InsuranceAnswer, said: string) => send("/api/bank/insurance", answer, () => said),
    separatePolicies: (txnIds: number[], clear: boolean, said: string) => send("/api/bank/insurance/separate", { txn_ids: txnIds, clear }, () => said),
    addPremium: (premium: HandPremium) => send("/api/bank/insurance/premiums", premium, () => "Premium added."),
    removePremium: (id: number) => send("/api/bank/insurance/premiums/remove", { id }, () => "Premium removed."),
    saveClaim: (claim: ClaimFields, said: string) => send("/api/bank/insurance/claims", claim, () => said),
    removeClaim: (id: number) => send("/api/bank/insurance/claims/remove", { id }, () => "Claim removed. Its bank payments stay."),
    answerRent: (txnId: number, isRent: boolean) =>
      send("/api/bank/family-rent", { txn_id: txnId, is_rent: isRent }, () => (isRent ? "Rent for tax." : "Not rent.")),
    saveRentRule: (rule: RentRule) =>
      send("/api/bank/family-rent/rules", rule, (d) => `Rule saved. It fits ${count(d.changed, "payment")} so far.`),
    removeRentRule: (key: RentRuleKey) =>
      send("/api/bank/family-rent/rules/remove", key, (d) => `Rule removed. It fitted ${count(d.changed, "payment")}.`),
    /** An empty note takes it away. With a friend, the payment is also part of the loan to them. */
    saveNote: (body: PaymentNote) =>
      send("/api/bank/notes", body, () => (body.friend ? "Saved to that friend's loan." : body.note.trim() ? "Note saved." : "Saved without a note.")),
    /** What the parts of a payment were for. Without any, the payment is one again. */
    split: (txnId: number, parts: SplitPart[]) =>
      send("/api/bank/splits", { txn_id: txnId, parts }, () => (parts.length > 0 ? `Split into ${parts.length} parts.` : "Split removed.")),
    /** Whose loan a payment is part of: a friend's id, or nobody's. */
    linkFriend: (txnId: number, to: { friend_id?: string }, said: string) =>
      send("/api/friends/payments", { txn_ids: [txnId], ...to }, () => said),
    addFriendCash: (friend: string, cash: FriendCash) => send(`/api/friends/${friend}/cash`, cash, () => "Cash added."),
    removeFriendCash: (friend: string, id: number) =>
      send(`/api/friends/${friend}/cash/${id}/remove`, {}, () => "Cash removed."),
    undo: (token: string) => send("/api/bank/undo", { token }, () => "Undone."),
  };
}

export type Decisions = ReturnType<typeof useDecisions>;
