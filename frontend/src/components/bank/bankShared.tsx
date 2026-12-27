import React from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { formatDayMonth } from "../../lib/istDate";
import { Money } from "../money/Money";

export type BankOverview = components["schemas"]["BankOverviewResponse"];
export type BankTransaction = components["schemas"]["BankTransactionDto"];

export interface BankScope {
  owner: string;
  accountId: string;
  /** A financial year as the server lists it, or "" for all. */
  fy: string;
  /** A month, such as 2025-04, or "" for the whole year. */
  month: string;
}

export function scopeQuery(scope: BankScope): URLSearchParams {
  const qs = new URLSearchParams();
  if (scope.owner) qs.set("owner", scope.owner);
  if (scope.accountId) qs.set("account_id", scope.accountId);
  if (scope.fy) qs.set("fy", scope.fy);
  if (scope.month) qs.set("month", scope.month);
  return qs;
}

export function postJson<T>(url: string, body: unknown): Promise<T> {
  return apiJson<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export const errorText = (err: unknown) =>
  err instanceof Error ? err.message : "The server did not answer.";

/** A year and month from the server, such as Apr 2025. */
export function monthLabel(month: string): string {
  const [year, number] = month.split("-").map(Number);
  return new Date(Date.UTC(year, number - 1, 1)).toLocaleDateString("en-IN", {
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

export const Rupees: React.FC<{ value: string | null; privacy: boolean; whole?: boolean }> = ({
  value,
  privacy,
  whole = false,
}) => <Money value={value} privacy={privacy} decimals={whole ? 0 : 2} />;

/** One bank payment or investment record in a list: day, amount, and what it says. */
export const RecordLine: React.FC<{
  day: string;
  text: string;
  detail?: string;
  amount: string;
  privacy: boolean;
  extra?: string | null;
}> = ({ day, text, detail, amount, privacy, extra }) => (
  <div className="flex items-start justify-between gap-3">
    <div className="min-w-0">
      <div className="break-words [overflow-wrap:anywhere]">{text}</div>
      <div className="text-xs text-ink-muted">
        {formatDayMonth(day)}
        {detail && ` · ${detail}`}
      </div>
    </div>
    <div className="shrink-0 text-right">
      <Rupees value={amount} privacy={privacy} />
      {extra && (
        <div className="text-xs text-ink-muted">
          + <Rupees value={extra} privacy={privacy} /> tax
        </div>
      )}
    </div>
  </div>
);
