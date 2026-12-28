import React, { useState } from "react";
import type { components } from "../../api/schema";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button } from "../../components/ui";
import { useLoaded } from "../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { digitsHidden } from "./bank/bankText";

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

/** What net worth has besides holdings, and which of it is from old statements. */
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
      {bank && (
        <p className="text-sm text-ink-muted">
          Includes <Money value={bank.value} privacy={privacy} /> in bank accounts, which gain and returns
          leave out
        </p>
      )}
      {bank?.old_value && (
        <p className="text-sm text-warning">
          Includes <Money value={bank.old_value} privacy={privacy} /> from old bank statements
        </p>
      )}
      {wallet && (
        <p className="text-sm text-ink-muted">
          Includes <Money value={wallet} privacy={privacy} /> of cash at US brokers
        </p>
      )}
      <Button variant="link" size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide the parts" : "Show the parts"}
      </Button>
      {open && <Details data={data} panId={panId} privacy={privacy} />}
    </div>
  );
};

/** Under the chart: where it steps, or stands still, because of the statements there are. */
export const BankOnChart: React.FC<{ bank: Overview["bank"]; privacy: boolean }> = ({ bank, privacy }) => {
  if (!bank) return null;
  return (
    <>
      {bank.starts.length > 0 && (
        <p className="text-sm text-ink-muted">
          A dot marks where a bank account&apos;s statements begin. The step there is money that was already
          yours, not a gain: {bank.starts.map((s) => `${formatDayMonth(s.day)}, ${digitsHidden(s.accounts.join(" and "), privacy)}`).join("; ")}.
        </p>
      )}
      {bank.gaps.length > 0 && (
        <p className="text-sm text-warning">
          Without a statement the last balance stays:{" "}
          {bank.gaps.map((g) => `${digitsHidden(g.account, privacy)}, ${formatDayMonth(g.start)} to ${formatDayMonth(g.end)}`).join("; ")}.
        </p>
      )}
    </>
  );
};
