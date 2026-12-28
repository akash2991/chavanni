import React from "react";
import type { components } from "../../../api/schema";
import { Button, buttonClass, Card } from "../../../components/ui";
import { useLoaded } from "../../hooks/useLoaded";
import { count, type BankOverview } from "./bankText";

type Reconcile = components["schemas"]["BankReconcileResponse"];

export const REVIEW_TITLE_ID = "bank-needs-your-help";

function openReview() {
  const title = document.getElementById(REVIEW_TITLE_ID);
  title?.scrollIntoView?.({ block: "start" });
  title?.focus({ preventScroll: true });
}

/** What is left to do, one line each, with the place to do it. */
export const ToDo: React.FC<{
  data: BankOverview;
  owner: string;
  refreshToken: number;
  onOpenReconcile: () => void;
  onOpenAccounts: () => void;
}> = ({ data, owner, refreshToken, onOpenReconcile, onOpenAccounts }) => {
  const matching = useLoaded<Reconcile>(
    `/api/bank/reconcile?limit=0${owner ? `&owner=${encodeURIComponent(owner)}` : ""}`,
    refreshToken
  );
  const unmatched = matching.data?.total.to_look_at ?? 0;
  const gaps = data.accounts.filter((a) => (!owner || a.owner_id === owner) && a.gaps.length > 0).length;
  const items = [
    unmatched > 0 && {
      text: `${count(unmatched, "thing doesn't", "things don't")} match between your bank and investments`,
      action: "See them", open: onOpenReconcile,
    },
    data.review_count > 0 && {
      text: `${count(data.review_count, "payment has", "payments have")} no category`,
      action: "Choose categories", open: openReview,
    },
    gaps > 0 && {
      text: `${count(gaps, "account is", "accounts are")} missing statements`,
      action: "See which", open: onOpenAccounts,
    },
    data.loans_to_confirm > 0 && {
      text: `${count(data.loans_to_confirm, "payee", "payees")} may be a loan to a friend`,
      action: "See on Loans", open: "#loans",
    },
  ].filter((item) => item !== false);
  if (items.length === 0 && !matching.failed) return null;
  return (
    <section className="min-w-0 space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Needs attention</h2>
      {items.length > 0 && (
        <Card>
          <ul>
            {items.map((item) => (
              <li
                key={item.action}
                className="flex flex-wrap items-center justify-between gap-x-4 border-b border-rule px-3 py-1.5 text-base last:border-b-0"
              >
                <span className="min-w-0">{item.text}</span>
                {typeof item.open === "string" ? (
                  <a href={item.open} className={buttonClass("link", "sm")}>{item.action} →</a>
                ) : (
                  <Button variant="link" size="sm" onClick={item.open}>
                    {item.action} →
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}
      {matching.failed && (
        <p role="alert" className="text-sm text-error">
          Couldn&apos;t check which investments are matched.{" "}
          <Button variant="link" size="sm" onClick={matching.retry}>
            Try again
          </Button>
        </p>
      )}
    </section>
  );
};
