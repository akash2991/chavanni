import React, { useCallback, useState } from "react";
import { EmptyState } from "../../components/common/EmptyState";
import { LoadError } from "../components/LoadError";
import { Button, Callout, Card, cx, IconButton, Tabs } from "../../components/ui";
import { X } from "../../components/ui/icons";
import type { components } from "../../api/schema";
import { useLoaded } from "../hooks/useLoaded";
import { useRangedReport } from "../hooks/useRangedReport";
import { AccountBalances, Accounts } from "../components/bank/Accounts";
import { DataAgeProvider } from "../components/UpdatedOn";
import { count, dayRange, type BankOverview } from "../components/bank/bankText";
import { FindPayment } from "../components/bank/FindPayment";
import { Categories, Months } from "../components/bank/Flows";
import { FilesLink } from "../components/FilesLink";
import { Family, Friends } from "../components/bank/People";
import { PeriodPicker } from "../components/bank/PeriodPicker";
import { Review } from "../components/bank/Review";
import { ToDo } from "../components/bank/ToDo";
import { TotalNotes, Totals } from "../components/bank/Totals";
import { NO_FILTERS, Transactions } from "../components/bank/Transactions";
import { useDecisions } from "../components/bank/useDecisions";

type BankMonths = components["schemas"]["BankMonthsResponse"];
type BalanceTrends = components["schemas"]["BankBalanceTrendsResponse"];
type View = "overview" | "transactions" | "accounts";

export interface BankPageProps {
  privacy: boolean;
  themeKey: string;
  /** The person or HUF chosen in the header, or "" for the family. */
  owner: string;
  /** Typed in the quick search, to look for as the page opens. */
  findText?: string;
  onOpenReconcile: () => void;
  onOpenHolding: (instrumentId: number) => void;
}

/** Money in and out of the bank accounts. Every figure comes from the server. */
export const BankPage: React.FC<BankPageProps> = ({
  privacy, owner, findText = "", onOpenReconcile, onOpenHolding,
}) => {
  const [view, setView] = useState<View>("overview");
  const [period, setPeriod] = useState("latest");
  const [filters, setFilters] = useState(NO_FILTERS);
  const [searching, setSearching] = useState(findText !== "");
  const [refreshToken, setRefreshToken] = useState(0);
  const changed = useCallback(() => setRefreshToken((n) => n + 1), []);
  const decisions = useDecisions(changed);

  const qs = new URLSearchParams({ period });
  if (owner) qs.set("owner", owner);
  const { data: loaded, failed, retry } = useLoaded<BankOverview>(`/api/bank/overview?${qs}`, refreshToken);
  // Neither follows the page's period: one is where a month is chosen from, the other a balance's past.
  const ofOwner = owner ? `?owner=${encodeURIComponent(owner)}` : "";
  const months = useRangedReport<BankMonths>("bank_months", `/api/bank/months${ofOwner}`, refreshToken);
  const lines = useRangedReport<BalanceTrends>("bank_balances", `/api/bank/balance-trends${ofOwner}`, refreshToken);
  const [last, setLast] = useState<{ owner: string; data: BankOverview } | null>(null);
  if (loaded && loaded !== last?.data) setLast({ owner, data: loaded });
  // Another period loads over the old figures, dimmed; another person's figures never stay.
  const data = loaded ?? (last?.owner === owner ? last.data : null);
  const empty = data !== null && data.accounts.length === 0;
  const actions = { decisions, onOpenReconcile, onOpenHolding };
  // "Latest full month" is a month too, and the bars mark it.
  const month =
    data?.period.start && (period.startsWith("month:") || period.endsWith("month") || period === "latest")
      ? data.period.start.slice(0, 7)
      : "";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h1 className="text-xl font-semibold tracking-tight">Bank</h1>
        <Button variant="link" size="sm" onClick={onOpenReconcile}>
          Match investments with payments in Reconcile →
        </Button>
      </div>
      {failed && <LoadError title="Bank transactions couldn't be loaded" message={failed} onRetry={retry} />}
      {!data && !failed && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {data && empty && (
        <EmptyState title="No bank statements yet" action={<FilesLink tab="bank" />}>
          With your statements here, this page shows where money came from and where it went, and checks every
          investment against its bank payment. They stay on this computer, and your net worth, returns and
          tax don&apos;t change.
        </EmptyState>
      )}
      {data && !empty && (
        <DataAgeProvider token={refreshToken} privacy={privacy}>
          <FindPayment
            key={findText}
            data={data}
            owner={owner}
            initialText={findText}
            refreshToken={refreshToken}
            privacy={privacy}
            onSearching={setSearching}
            {...actions}
          />
          {/* Kept in place while results show, so its filters and page are as they were. */}
          <div className="space-y-4" hidden={searching}>
            <Tabs<View>
              label="Bank views"
              value={view}
              onValueChange={setView}
              items={[
                { value: "overview", label: "Overview" },
                { value: "transactions", label: "Transactions" },
                { value: "accounts", label: "Accounts" },
              ]}
            />
            {view !== "accounts" && (
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <PeriodPicker value={period} years={data.years} onChange={setPeriod} />
                <p role="status" className="text-base font-semibold">
                  {data.period.start && data.period.end ? dayRange(data.period.start, data.period.end) : "All statements"}
                </p>
                {view === "overview" && (
                  <p className="text-sm text-ink-muted">
                    For the totals, categories and family transfers. Months and account lines have their own dates.
                  </p>
                )}
              </div>
            )}
            {view === "overview" && (
              <div className={cx("space-y-6", !loaded && !failed && "opacity-60")} aria-busy={!loaded && !failed}>
                <div className="space-y-2">
                  <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
                    <Totals data={data} privacy={privacy} />
                    <Months
                      key={owner}
                      report={months}
                      selected={month}
                      privacy={privacy}
                      onSelect={(next) => setPeriod(`month:${next}`)}
                    />
                  </div>
                  <TotalNotes data={data} privacy={privacy} />
                </div>
                <ToDo
                  data={data}
                  owner={owner}
                  refreshToken={refreshToken}
                  onOpenReconcile={onOpenReconcile}
                  onOpenAccounts={() => setView("accounts")}
                />
                <AccountBalances
                  data={data}
                  lines={lines}
                  owner={owner}
                  privacy={privacy}
                  onOpen={(id) => {
                    setFilters({ ...NO_FILTERS, accountId: String(id) });
                    setPeriod("all");
                    setView("transactions");
                  }}
                />
                <Categories
                  data={data}
                  privacy={privacy}
                  onOpen={(category, direction) => {
                    setFilters({ ...NO_FILTERS, category, direction });
                    setView("transactions");
                  }}
                />
                <Review data={data} owner={owner} refreshToken={refreshToken} privacy={privacy} decisions={decisions} />
                <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                  <Friends friends={data.friends} privacy={privacy} decisions={decisions} />
                  <Family flows={data.family} privacy={privacy} />
                </div>
              </div>
            )}
            {view === "transactions" && (
              <>
                {data.review_count > 0 && filters.category !== "needs_review" && (
                  <Button variant="link" size="sm" onClick={() => setView("overview")}>
                    {count(data.review_count, "payment needs", "payments need")} a category →
                  </Button>
                )}
                <Transactions
                  data={data}
                  owner={owner}
                  period={period}
                  filters={filters}
                  onFilters={setFilters}
                  refreshToken={refreshToken}
                  privacy={privacy}
                  {...actions}
                />
              </>
            )}
            {view === "accounts" && (
              <Accounts data={data} lines={lines} owner={owner} privacy={privacy} />
            )}
          </div>
        </DataAgeProvider>
      )}
      {decisions.notice && (
        <div role="status" className="sticky bottom-20 z-(--z-lifted) lg:bottom-3">
          <Callout
            tone={decisions.notice.failed ? "error" : "success"}
            role="none"
            action={
              <span className="flex items-center gap-1">
                {decisions.notice.undo && (
                  <Button size="sm" loading={decisions.busy} onClick={() => void decisions.undo(decisions.notice!.undo!)}>
                    Undo
                  </Button>
                )}
                <IconButton label="Close this message" size="sm" onClick={decisions.dismiss}>
                  <X />
                </IconButton>
              </span>
            }
          >
            {decisions.notice.text}
          </Callout>
        </div>
      )}
    </div>
  );
};
