import React, { useEffect, useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { formatDayMonth } from "../../lib/istDate";
import { DualMoney, FxRateNote } from "../money/DualMoney";
import { Money } from "../money/Money";
import { Badge, Button, Callout, Card } from "../ui";
import { ChevronDown, ChevronRight } from "../ui/icons";

type Wallets = components["schemas"]["UsWalletsResponse"];
type Wallet = components["schemas"]["UsWalletDto"];
type Statement = components["schemas"]["UsWalletStatementResponse"];
type Entry = components["schemas"]["UsWalletEntryDto"];

const PAGE_SIZE = 10;
const WHAT: Record<string, string> = {
  deposit: "Deposit",
  withdrawal: "Withdrawal to your bank",
  buy: "Bought",
  sell: "Sold",
  dividend: "Dividend",
  interest: "Interest",
};

/** Load `url`; a new URL or token drops what the old one answered. */
function useLoaded<T>(url: string, token: unknown) {
  const [loaded, setLoaded] = useState<{ url: string; data: T } | null>(null);
  const [error, setError] = useState<{ url: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    apiJson<T>(url, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        setLoaded({ url, data });
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError({ url, message: err instanceof Error ? err.message : "The server did not answer." });
      });
    return () => controller.abort();
  }, [url, token, attempt]);
  // Never another person's figures while the new ones load, nor old ones after a failed refresh.
  const failed = error?.url === url ? error.message : null;
  return {
    failed,
    data: !failed && loaded?.url === url ? loaded.data : null,
    retry: () => setAttempt((n) => n + 1),
  };
}

const LoadError: React.FC<{ title: string; message: string; onRetry: () => void }> = ({
  title,
  message,
  onRetry,
}) => (
  <Callout
    tone="error"
    title={title}
    action={
      <Button size="sm" onClick={onRetry}>
        Try again
      </Button>
    }
  >
    {message}
  </Callout>
);

const Dollars: React.FC<{ value: string | null; privacy: boolean }> = ({ value, privacy }) => (
  <Money value={value} privacy={privacy} currency="USD" decimals={2} />
);

const EntryRow: React.FC<{ entry: Entry; privacy: boolean }> = ({ entry, privacy }) => {
  const unknown = entry.money_in === null && entry.money_out === null;
  const out = entry.kind === "buy" || entry.kind === "withdrawal";
  return (
    <tr>
      <td className="whitespace-nowrap">{formatDayMonth(entry.day)}</td>
      <td>
        {WHAT[entry.kind] ?? entry.kind}
        {entry.name && ` ${entry.name}`}
        {Number(entry.fees) !== 0 && (
          <div className="text-xs text-ink-muted">
            {entry.kind === "buy" ? "Includes" : "After"}{" "}
            <Dollars value={entry.fees} privacy={privacy} /> fees
          </div>
        )}
        {Number(entry.tax_withheld) !== 0 && (
          <div className="text-xs text-ink-muted">
            After <Dollars value={entry.tax_withheld} privacy={privacy} /> tax withheld
          </div>
        )}
      </td>
      <td className="num">
        {(entry.money_in !== null || (unknown && !out)) && (
          <Dollars value={entry.money_in} privacy={privacy} />
        )}
      </td>
      <td className="num">
        {(entry.money_out !== null || (unknown && out)) && (
          <Dollars value={entry.money_out} privacy={privacy} />
        )}
      </td>
      <td className="num font-semibold">
        <Dollars value={entry.balance} privacy={privacy} />
      </td>
    </tr>
  );
};

const WalletStatement: React.FC<{ wallet: Wallet; refreshToken: unknown; privacy: boolean }> = ({
  wallet,
  refreshToken,
  privacy,
}) => {
  const [offset, setOffset] = useState(0);
  const qs = new URLSearchParams({
    pan_id: wallet.pan_id ?? "",
    instrument_id: String(wallet.instrument_id),
    limit: String(PAGE_SIZE),
    offset: String(offset),
  });
  const { data, failed, retry } = useLoaded<Statement>(`/api/us-wallet/statement?${qs}`, refreshToken);
  const label = `US wallet statement, ${wallet.label}`;
  const total = data?.total_count ?? wallet.entry_count;
  if (failed) {
    return <LoadError title="The statement couldn't be loaded" message={failed} onRetry={retry} />;
  }
  return (
    <div>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`${label} table`}>
        <table
          className="cv-ledger-table max-sm:[&_:is(td,th)]:px-1.5!"
          aria-label={label}
          aria-busy={data === null}
        >
          <thead>
            <tr>
              <th>Date</th>
              <th>What</th>
              <th className="num">In</th>
              <th className="num">Out</th>
              <th className="num">Balance</th>
            </tr>
          </thead>
          <tbody>
            {data?.entries.map((entry, i) => (
              <EntryRow key={offset + i} entry={entry} privacy={privacy} />
            ))}
          </tbody>
        </table>
      </div>
      {total > PAGE_SIZE && (
        <div className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm text-ink-muted">
          <Button size="sm" disabled={offset === 0} onClick={() => setOffset((n) => n - PAGE_SIZE)}>
            Newer
          </Button>
          <Button
            size="sm"
            disabled={offset + PAGE_SIZE >= total}
            onClick={() => setOffset((n) => n + PAGE_SIZE)}
          >
            Older
          </Button>
          <span>
            {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
          </span>
        </div>
      )}
    </div>
  );
};

const Parts: React.FC<{ wallet: Wallet; privacy: boolean }> = ({ wallet, privacy }) => {
  const parts: [string, string, "+" | "−"][] = [
    ["Deposited", wallet.deposited, "+"],
    ["Sold", wallet.sold, "+"],
    ["Dividends, after tax withheld", wallet.dividends, "+"],
    ["Interest", wallet.interest, "+"],
    ["Bought", wallet.bought, "−"],
    ["Fees", wallet.fees, "−"],
    ["Withdrawn", wallet.withdrawn, "−"],
  ];
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-2 px-3 text-sm sm:grid-cols-4">
      {parts
        .filter(([, value]) => Number(value) !== 0)
        .map(([name, value, sign]) => (
          <div key={name}>
            <dt className="text-ink-muted">{name}</dt>
            <dd className="font-semibold">
              {sign} <Dollars value={value} privacy={privacy} />
            </dd>
          </div>
        ))}
      {Number(wallet.tax_withheld) !== 0 && (
        <div>
          <dt className="text-ink-muted">Tax withheld on dividends</dt>
          <dd>
            <Dollars value={wallet.tax_withheld} privacy={privacy} />
          </dd>
        </div>
      )}
    </dl>
  );
};

const WalletRow: React.FC<{
  wallet: Wallet;
  startOpen: boolean;
  refreshToken: unknown;
  privacy: boolean;
}> = ({ wallet, startOpen, refreshToken, privacy }) => {
  const [open, setOpen] = useState(startOpen);
  return (
    <li className="border-t border-rule first:border-t-0">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 px-3 py-2">
        <div className="min-w-0">
          <Button
            size="sm"
            variant="ghost"
            aria-expanded={open}
            aria-label={`${wallet.label}, ${wallet.broker}: what makes up this balance`}
            onClick={() => setOpen((v) => !v)}
            icon={open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
          >
            <span className="font-semibold">{wallet.label}</span>
          </Button>
          <div className="px-2 text-sm text-ink-muted">
            {wallet.broker} · last entry {formatDayMonth(wallet.last_entry)}
          </div>
        </div>
        <div className="text-right font-semibold">
          <DualMoney
            value={wallet.balance_inr}
            native={wallet.balance}
            nativeCurrency="USD"
            privacy={privacy}
          />
        </div>
      </div>
      {!wallet.counted && (
        <div className="space-y-1 px-3 pb-2 text-sm text-warning">
          <Badge tone="warning">Incomplete: not in net worth</Badge>
          {wallet.problems.map((problem) => (
            <p key={problem}>{problem}</p>
          ))}
        </div>
      )}
      {wallet.replaced.map((cash) => (
        <p key={cash.instrument_id} className="px-3 pb-2 text-sm text-ink-muted">
          “{cash.name}”, entered by hand, is no longer counted: this wallet replaces it.
        </p>
      ))}
      {open && (
        <div className="space-y-3 pb-2">
          <Parts wallet={wallet} privacy={privacy} />
          <WalletStatement wallet={wallet} refreshToken={refreshToken} privacy={privacy} />
        </div>
      )}
    </li>
  );
};

/** Dollar cash at a US broker: each person's balance, what it is made of, and the statement. */
export const OverviewUsWallet: React.FC<{
  panId: string;
  bucket: string;
  /** Changes when the page's own data is loaded again, so this follows an import or an edit. */
  refreshToken: unknown;
  privacy: boolean;
  /** Only the wallets behind this holding, already open. */
  instrumentId?: number;
}> = ({ panId, bucket, refreshToken, privacy, instrumentId }) => {
  const qs = new URLSearchParams({ bucket });
  if (panId) qs.set("pan_id", panId);
  const { data, failed, retry } = useLoaded<Wallets>(`/api/us-wallet?${qs}`, refreshToken);
  const wallets = (data?.wallets ?? []).filter(
    (w) => instrumentId === undefined || w.instrument_id === instrumentId
  );
  const errors = data?.errors ?? [];
  if (!failed && wallets.length === 0 && errors.length === 0) return null;
  const left = wallets.filter((w) => !w.counted).length;
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">US wallet</h2>
      {failed && (
        <LoadError title="US wallet couldn't be loaded" message={failed} onRetry={retry} />
      )}
      {errors.length > 0 && (
        <Callout tone="error" title="US wallet isn't shown: the saved list of deposits has a problem">
          <ul className="list-disc pl-5">
            {errors.map((message) => (
              <li key={message}>{message}</li>
            ))}
          </ul>
        </Callout>
      )}
      {data && wallets.length > 0 && (
        <Card>
          <ul>
            {wallets.map((w) => (
              <WalletRow
                key={`${w.pan_id}-${w.instrument_id}`}
                wallet={w}
                startOpen={instrumentId !== undefined && wallets.length === 1}
                refreshToken={refreshToken}
                privacy={privacy}
              />
            ))}
          </ul>
          {instrumentId === undefined && wallets.length > 1 && data.total !== null && (
            <div className="flex items-start justify-between gap-3 border-t border-rule px-3 py-2 font-semibold">
              <span>
                Total
                {left > 0 && (
                  <span className="font-normal text-ink-muted"> without {left} incomplete</span>
                )}
              </span>
              <span className="text-right">
                <DualMoney
                  value={data.total_inr}
                  native={data.total}
                  nativeCurrency="USD"
                  privacy={privacy}
                />
              </span>
            </div>
          )}
          <div className="border-t border-rule px-3 py-2 text-sm text-ink-muted">
            <p>
              Worked out from your files: deposits, sales and dividends after tax withheld, less
              purchases, fees and withdrawals.
              {bucket === "us_stocks" && " It counts as cash, so it isn't in the US stocks total above."}
            </p>
            <FxRateNote currency="USD" rate={data.fx_rate} date={data.fx_rate_date} />
          </div>
        </Card>
      )}
    </section>
  );
};
