import React, { useState } from "react";
import type { components } from "../../api/schema";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button } from "../../components/ui";
import { useLoaded } from "../../hooks/useLoaded";
import { formatDayMonth } from "../../lib/istDate";
import { digitsHidden } from "./bank/bankText";

type Overview = components["schemas"]["OverviewResponse"];
type Notes = components["schemas"]["NetWorthNotesResponse"];

const Transfer: React.FC<{ t: Notes["untold_transfers"][number]; privacy: boolean }> = ({ t, privacy }) => (
  <li>
    {formatDayMonth(t.day)}: <Money value={t.amount} privacy={privacy} /> from{" "}
    {t.counted_twice ? t.old_owner : t.other_owner} to {t.counted_twice ? t.other_owner : t.old_owner}
  </li>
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
      {notes && notes.untold_transfers.length > 0 && (
        <div>
          <p className="text-warning">
            Family transfers after an old balance:{" "}
            <Money value={notes.counted_twice ?? "0.00"} privacy={privacy} /> may count twice, and{" "}
            <Money value={notes.counted_nowhere ?? "0.00"} privacy={privacy} /> may be missing. Net worth isn&apos;t
            changed for them.
          </p>
          <details>
            <summary className="cursor-pointer">Transfers ({notes.untold_transfers.length})</summary>
            <ul>
              {notes.untold_transfers.map((t, i) => (
                <Transfer key={i} t={t} privacy={privacy} />
              ))}
            </ul>
          </details>
        </div>
      )}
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
