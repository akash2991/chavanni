import React, { useState } from "react";
import type { components } from "../../api/schema";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button } from "../../components/ui";
import { useLoaded } from "../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { rupeeText, type CurrencyView } from "../lib/currency";
import { digitsHidden } from "./bank/bankText";
import { Fact } from "./FigureCard";
import { OneMark, type Note } from "./OneMark";

type Overview = components["schemas"]["OverviewResponse"];
type Notes = components["schemas"]["NetWorthNotesResponse"];

/** An old balance is a doubt, not an amount: other money may have moved that no statement here shows. */
const Unsure: React.FC<{ u: Notes["unsure_balances"][number]; privacy: boolean }> = ({ u, privacy }) => (
  <div>
    <p className="text-warning">
      {u.owner}&apos;s balance in {digitsHidden(u.accounts.join(" and "), privacy)} is old:{" "}
      <Money value={u.balance} privacy={privacy} /> on {formatDayMonth(u.as_of)}. Since then{" "}
      {u.left && (
        <>
          <Money value={u.left} privacy={privacy} /> left it for family accounts
        </>
      )}
      {u.left && u.reached && " and "}
      {u.reached && (
        <>
          <Money value={u.reached} privacy={privacy} /> reached it from family accounts
        </>
      )}
      , so the real balance isn&apos;t known.
      {u.too_high_by_at_most && (
        <>
          {" "}
          Net worth can be too high by at most <Money value={u.too_high_by_at_most} privacy={privacy} />, unless
          the account was overdrawn.
        </>
      )}
    </p>
    <details>
      <summary className="cursor-pointer">Transfers ({u.transfers.length})</summary>
      <ul>
        {u.transfers.map((t, i) => (
          <li key={i}>
            {formatDayMonth(t.day)}: <Money value={t.amount} privacy={privacy} /> from{" "}
            {t.left ? u.owner : t.other_owner} to {t.left ? t.other_owner : u.owner}
          </li>
        ))}
      </ul>
    </details>
  </div>
);

const Details: React.FC<{ data: Overview; panId: string; privacy: boolean }> = ({ data, panId, privacy }) => {
  const { data: notes, failed } = useLoaded<Notes>(
    `/api/net-worth-notes${panId ? `?pan_id=${encodeURIComponent(panId)}` : ""}`,
    data
  );
  const us = notes?.us_account;
  return (
    <div className="space-y-2 text-sm text-ink-muted">
      <ul>
        {(data.bank?.accounts ?? []).map((a) => (
          <li key={`${a.owner}-${a.account}`} className={a.old ? "text-warning" : undefined}>
            {a.owner}, {digitsHidden(a.account, privacy)}: <Money value={a.balance} privacy={privacy} />
            {a.as_of ? ` on ${formatDayMonth(a.as_of)}${a.old ? " (old)" : ""}` : ", no statement yet"}
          </li>
        ))}
      </ul>
      {failed && <p role="alert">Transfers since the old balances couldn&apos;t be loaded.</p>}
      {notes?.unsure_balances.map((u) => (
        <Unsure key={`${u.owner}-${u.accounts.join()}`} u={u} privacy={privacy} />
      ))}
      {us && (
        <p>
          US account, shares and cash: put in <Money value={us.put_in} privacy={privacy} />, worth{" "}
          <Money value={us.value} privacy={privacy} />, gain{" "}
          <Money value={us.gain} privacy={privacy} signed />, XIRR{" "}
          <ReturnBadge kind="XIRR" ratePct={us.xirr_pct} annualised={us.xirr_annualised} compact />
        </p>
      )}
    </div>
  );
};

/** Assets and loans, which net worth is the difference of. Nothing without a loan. */
export const AfterLoans: React.FC<{ data: Overview; privacy: boolean }> = ({ data, privacy }) =>
  data.loans ? (
    <dl className="flex flex-wrap gap-x-6 gap-y-1 text-base font-semibold">
      <Fact name="Assets">
        <Money value={data.total_assets} privacy={privacy} />
      </Fact>
      {Number(data.loans.owed) > 0 && (
        <Fact name="Loans">
          −<Money value={data.loans.owed} privacy={privacy} />
        </Fact>
      )}
      {Number(data.loans.lent) > 0 && (
        <Fact name="Lent to family">
          +<Money value={data.loans.lent} privacy={privacy} />
        </Fact>
      )}
    </dl>
  ) : null;

/** What net worth has besides holdings, for the headline's mark. Its quality names old balances. */
export function besidesHoldings(data: Overview, privacy: boolean, view: CurrencyView): Note[] {
  const { bank, us_wallet_value: wallet } = data;
  const money = (value: string) => rupeeText(value, privacy, view);
  return [
    bank && {
      label: "Bank accounts",
      note: `${bank.value === null ? "Their balance isn't known" : `${money(bank.value)} is in them`}. Gain and returns leave it out.`,
    },
    wallet && {
      label: "Cash at US brokers",
      note: `${money(wallet)}. Gain and returns leave it out.`,
    },
  ].filter((n): n is Note => Boolean(n));
}

/** The accounts and the US cash inside net worth, one by one. */
export const NetWorthParts: React.FC<{ data: Overview; panId: string; privacy: boolean }> = ({
  data,
  panId,
  privacy,
}) => {
  const [open, setOpen] = useState(false);
  const { bank, us_wallet_value: wallet } = data;
  if (!bank && !wallet) return null;
  return (
    <div className="space-y-1">
      <Button variant="link" size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide the parts" : "Show the parts"}
      </Button>
      {open && <Details data={data} panId={panId} privacy={privacy} />}
    </div>
  );
};

/** Under the chart: where it steps, or stands still, because of the statements there are. */
export const BankOnChart: React.FC<{ bank: Overview["bank"]; privacy: boolean }> = ({ bank, privacy }) => {
  if (!bank || bank.starts.length + bank.gaps.length === 0) return null;
  const starts = bank.starts.map((s) => `${formatDayMonth(s.day)}, ${digitsHidden(s.accounts.join(" and "), privacy)}`);
  const gaps = bank.gaps.map(
    (g) => `${digitsHidden(g.account, privacy)}, ${formatDayMonth(g.start)} to ${formatDayMonth(g.end)}`
  );
  return (
    <p className="flex items-center gap-1 text-sm text-ink-muted">
      {[starts.length > 0 && "Bank accounts added", gaps.length > 0 && "Bank statements missing"]
        .filter(Boolean)
        .join(" · ")}
      <OneMark
        subject="bank money in this chart"
        privacy={privacy}
        notes={[
          starts.length > 0 && {
            label: "Dots",
            note: `They mark where a bank account's statements begin. The step there is money that was already yours, not a gain: ${starts.join("; ")}.`,
          },
          gaps.length > 0 && {
            label: "Missing statements",
            note: `Without a statement the last balance stays: ${gaps.join("; ")}.`,
          },
        ]}
      />
    </p>
  );
};
