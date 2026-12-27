import React, { useState } from "react";
import { BankImportTab } from "../components/bank/BankImportTab";
import { BankOverviewTab } from "../components/bank/BankOverviewTab";
import { BankTransactionsTab } from "../components/bank/BankTransactionsTab";
import { monthLabel, scopeQuery, type BankOverview, type BankScope } from "../components/bank/bankShared";
import { EmptyState } from "../components/common/EmptyState";
import { LoadError } from "../components/common/LoadError";
import { Button, Card, Select, Tabs } from "../components/ui";
import { useLoaded } from "../hooks/useLoaded";

type View = "overview" | "transactions" | "review" | "import";

/** April to March of a financial year. */
function monthsOf(fy: string): string[] {
  const year = Number(fy.slice(0, 4));
  return Array.from({ length: 12 }, (_, i) => {
    const month = ((i + 3) % 12) + 1;
    return `${month > 3 ? year : year + 1}-${String(month).padStart(2, "0")}`;
  });
}

const Filters: React.FC<{
  data: BankOverview;
  scope: BankScope;
  onScope: (scope: BankScope) => void;
}> = ({ data, scope, onScope }) => {
  const accounts = data.accounts.filter((a) => !scope.owner || a.owner_id === scope.owner);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Select
        label="Person"
        className="sm:w-48"
        value={scope.owner}
        onValueChange={(owner) => onScope({ ...scope, owner, accountId: "" })}
        options={[
          { value: "", label: "Whole family" },
          ...data.owners
            .filter((o) => o.has_account || o.id === scope.owner)
            .map((o) => ({ value: o.id, label: o.label })),
        ]}
      />
      <Select
          label="Account"
          className="sm:w-48"
          value={scope.accountId}
          onValueChange={(accountId) => onScope({ ...scope, accountId })}
          options={[
            { value: "", label: "All accounts" },
            ...accounts.map((a) => ({
              value: String(a.id),
              label: `${a.bank} ••${a.last4}`,
              hint: a.owner_label,
            })),
          ]}
        />
      <Select
        label="Financial year"
        className="sm:w-48"
        value={scope.fy}
        onValueChange={(fy) => onScope({ ...scope, fy, month: "" })}
        options={[
          { value: "", label: "All years" },
          ...data.years.map((fy) => ({ value: fy, label: `FY ${fy}` })),
        ]}
      />
      {scope.fy && (
        <Select
          label="Month"
          className="sm:w-48"
          value={scope.month}
          onValueChange={(month) => onScope({ ...scope, month })}
          options={[
            { value: "", label: "All months" },
            ...monthsOf(scope.fy).map((m) => ({ value: m, label: monthLabel(m) })),
          ]}
        />
      )}
    </div>
  );
};

export interface BankPageProps {
  privacy: boolean;
  themeKey: string;
  /** The person chosen in the header when the page opens. */
  initialOwner: string;
  /** Open on Import, as when Reconcile asks for statements. */
  startOnImport: boolean;
  onOpenReconcile: () => void;
}

export const BankPage: React.FC<BankPageProps> = ({
  privacy,
  themeKey,
  initialOwner,
  startOnImport,
  onOpenReconcile,
}) => {
  const [scope, setScope] = useState<BankScope>({
    owner: initialOwner,
    accountId: "",
    fy: "",
    month: "",
  });
  const [chosenView, setView] = useState<View>(startOnImport ? "import" : "overview");
  const [category, setCategory] = useState("");
  const [refreshToken, setRefreshToken] = useState(0);
  const changed = () => setRefreshToken((n) => n + 1);
  const { data, failed, retry } = useLoaded<BankOverview>(
    `/api/bank/overview?${scopeQuery(scope)}`,
    refreshToken
  );
  const [lastData, setLastData] = useState<BankOverview | null>(null);
  if (data && data !== lastData) setLastData(data);
  // The filters stay on screen while the figures for a new choice load.
  const shell = data ?? lastData;
  const empty = shell !== null && shell.accounts.length === 0;
  const view = empty ? "import" : chosenView;
  const toReview = data?.by_category
    .filter((c) => c.category === "needs_review")
    .reduce((sum, c) => sum + c.count, 0);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Bank</h1>
        <p className="text-base text-ink-muted">
          Money in and out of your bank accounts.{" "}
          <Button variant="link" size="sm" onClick={onOpenReconcile}>
            Check investments against these payments in Reconcile →
          </Button>
        </p>
      </div>
      {failed && (
        <LoadError title="Bank transactions couldn't be loaded" message={failed} onRetry={retry} />
      )}
      {!shell && !failed && <Card className="h-64 animate-pulse" aria-busy="true" />}
      {shell && empty && (
        <EmptyState title="No bank statements yet">
          Add your statements to see where money came from and where it went, and to check every
          investment against its bank payment. They stay on this computer, and your net worth, returns
          and tax don&apos;t change.
        </EmptyState>
      )}
      {shell && !empty && (
        <>
          <Tabs<View>
            label="Bank views"
            value={view}
            onValueChange={setView}
            items={[
              { value: "overview", label: "Overview" },
              { value: "transactions", label: "Transactions" },
              { value: "review", label: "Needs review", count: toReview },
              { value: "import", label: "Import" },
            ]}
          />
          {view !== "import" && (
            <Filters data={shell} scope={scope} onScope={setScope} />
          )}
        </>
      )}
      {view === "overview" && data && !empty && (
        <BankOverviewTab
          data={data}
          privacy={privacy}
          themeKey={themeKey}
          onChanged={changed}
          onOpenCategory={(next) => {
            setCategory(next);
            setView(next === "needs_review" ? "review" : "transactions");
          }}
        />
      )}
      {view === "overview" && !data && shell && !failed && (
        <Card className="h-64 animate-pulse" aria-busy="true" />
      )}
      {shell && (view === "transactions" || view === "review") && (
        <BankTransactionsTab
          key={view}
          data={shell}
          scope={scope}
          review={view === "review"}
          category={category}
          onCategory={setCategory}
          refreshToken={refreshToken}
          privacy={privacy}
          onChanged={changed}
        />
      )}
      {shell && view === "import" && (
        <BankImportTab data={shell} privacy={privacy} onImported={changed} />
      )}
    </div>
  );
};
