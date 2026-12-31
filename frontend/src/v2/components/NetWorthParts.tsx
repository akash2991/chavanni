import React from "react";
import type { components } from "../../api/schema";
import { formatDayMonth } from "../../lib/istDate";
import { rupeeText, type CurrencyView } from "../lib/currency";
import { digitsHidden } from "./bank/bankText";
import { Fact } from "./FigureCard";
import { ShortMoney } from "./money/ShortMoney";
import { OneMark, type Note } from "./OneMark";

type Overview = components["schemas"]["OverviewResponse"];
type Notes = components["schemas"]["NetWorthNotesResponse"];

/** Old balances that family transfers have changed since. It is a doubt, not an amount: other money may have moved too. */
export function sinceOldBalances(notes: Notes | null, failed: boolean, privacy: boolean, view: CurrencyView): Note[] {
  if (failed) return [{ label: "Old bank balances", note: "Transfers since then couldn't be loaded." }];
  const money = (value: string | null) => (value === null ? "—" : rupeeText(value, privacy, view));
  return (notes?.unsure_balances ?? []).map((u) => {
    const moved = [
      u.left && `${money(u.left)} left it for family accounts`,
      u.reached && `${money(u.reached)} reached it from family accounts`,
    ].filter(Boolean);
    const most = u.too_high_by_at_most
      ? ` Net worth can be too high by at most ${money(u.too_high_by_at_most)}, unless the account was overdrawn.`
      : "";
    return {
      label: `${u.owner}'s old bank balance`,
      note: `${money(u.balance)} on ${formatDayMonth(u.as_of)}. Since then ${moved.join(" and ")}, so the real balance isn't known.${most}`,
    };
  });
}

/** Assets and loans, which net worth is the difference of. Nothing without a loan. */
export const AfterLoans: React.FC<{ data: Overview; privacy: boolean }> = ({ data, privacy }) =>
  data.loans ? (
    <dl className="flex flex-wrap gap-x-6 gap-y-1 text-base font-semibold">
      <Fact name="Assets">
        <ShortMoney reach value={data.total_assets} privacy={privacy} />
      </Fact>
      {Number(data.loans.owed) > 0 && (
        <Fact name="Loans">
          −<ShortMoney reach value={data.loans.owed} privacy={privacy} />
        </Fact>
      )}
      {Number(data.loans.lent) > 0 && (
        <Fact name="Lent to family">
          +<ShortMoney reach value={data.loans.lent} privacy={privacy} />
        </Fact>
      )}
    </dl>
  ) : null;

/** What net worth has besides holdings, for the headline's mark. Its quality names old balances. */
export function besidesHoldings(data: Overview, privacy: boolean, view: CurrencyView): Note[] {
  const { bank, us_wallet_value: wallet, us_wallet_cost_unknown: noCost } = data;
  const money = (value: string) => rupeeText(value, privacy, view);
  return [
    bank && {
      label: "Bank accounts",
      note: `${bank.value === null ? "Their balance isn't known" : `${money(bank.value)} is in them`}. Gain and returns leave it out.`,
    },
    wallet && {
      label: "Cash at US brokers",
      note: `${money(wallet)}. Invested, gain and returns count it too, in rupees${noCost ? `, but for ${money(noCost)} without a known rupee cost` : ""}.`,
    },
  ].filter((n): n is Note => Boolean(n));
}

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
