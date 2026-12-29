import React from "react";
import type { components } from "../../../api/schema";
import { formatDayMonth } from "../../../lib/istDate";
import { useLoaded } from "../../hooks/useLoaded";
import { Rupees } from "../bank/bankShared";
import { digitsHidden, HIDDEN } from "../bank/bankText";
import { SourceFile } from "../bank/SourceFile";
import { Fact } from "../FigureCard";
import { LoadError } from "../LoadError";

type Explained = components["schemas"]["BankExplainedDto"];

/** The bank payment behind a transfer, to read. Bank is where it can be changed. */
export const BankPayment: React.FC<{ id: number; token: unknown; privacy: boolean }> = ({ id, token, privacy }) => {
  const { data, failed, retry } = useLoaded<Explained>(`/api/bank/transactions/${id}`, token);
  if (failed) return <LoadError title="The bank payment couldn't be loaded" message={failed} onRetry={retry} />;
  if (!data) return <p role="status" className="text-sm text-ink-muted">Loading the bank payment…</p>;
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm whitespace-normal sm:grid-cols-4">
      <Fact name="Bank account">{digitsHidden(data.account, privacy)}</Fact>
      <Fact name="Date">{formatDayMonth(data.day)}</Fact>
      <Fact name="Amount"><Rupees value={data.amount} privacy={privacy} /></Fact>
      {data.source && (
        <Fact name="Statement">
          <SourceFile name={data.source.file_name} fileId={data.source.file_id} row={data.source.row} privacy={privacy} />
        </Fact>
      )}
      {data.narration && (
        <div className="col-span-full min-w-0 break-words [overflow-wrap:anywhere]">
          <Fact name="Bank's text">{privacy ? HIDDEN : data.narration}</Fact>
        </div>
      )}
    </dl>
  );
};
