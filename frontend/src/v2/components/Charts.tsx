import React, { useEffect, useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import { InfoTip } from "../../components/common/InfoTip";
import type { RangeChoice } from "../hooks/useRangedReport";
import { useRemembered } from "../hooks/useRemembered";
import { PanelRange, rangeText } from "./PanelRange";
import { Button, SegmentedControl } from "../../components/ui";
import { ReturnBadge } from "../../components/money/Money";
import { formatDayMonth } from "../../lib/istDate";
import { pastAmountsNote, rupeeSymbol, tableRupees, useCurrency } from "../lib/currency";
import { hasIndex } from "../lib/buckets";
import type { OverviewNavigate } from "../lib/navigate";
import { BankOnChart } from "./NetWorthParts";

type OverviewResponse = components["schemas"]["OverviewResponse"];

type BuildOption = typeof import("./netWorthOption").netWorthOption;

/** Loads beside ECharts, not with the page. Null until then, while the chart is empty anyway. */
function useNetWorthOption(): BuildOption | null {
  const [loaded, setLoaded] = useState<{ build?: BuildOption; error?: unknown }>({});
  useEffect(() => {
    let here = true;
    import("./netWorthOption").then(
      (m) => here && setLoaded({ build: m.netWorthOption }),
      (error: unknown) => here && setLoaded({ error })
    );
    return () => {
      here = false;
    };
  }, []);
  // The page then says that a file is missing, as for any other of its files.
  if (loaded.error) throw loaded.error;
  return loaded.build ?? null;
}

const PLAIN = ["wealth", "twr"] as const;
const SHOWN = [...PLAIN, "year"] as const;

export const NetWorthChart: React.FC<{
  data: OverviewResponse;
  /** Some types aren't compared with an index. */
  bucket: string;
  range: RangeChoice;
  themeKey: string;
  privacy: boolean;
  onNavigate: OverviewNavigate;
  /** On an asset type's page, where there is no bank money or loan. */
  ofType?: boolean;
  /** Another chart to switch to, by year. It gets the switch to show among its own controls. */
  byYear?: (control: React.ReactNode) => React.ReactNode;
}> = ({ data, bucket, range, themeKey, privacy, onNavigate, ofType = false, byYear }) => {
  const compared = hasIndex(bucket);
  const [remembered, setShown] = useRemembered(ofType ? "type_value_shown" : "net_worth_shown", byYear ? SHOWN : PLAIN, "wealth");
  const shown = remembered === "twr" && !compared ? "wealth" : remembered;
  const mode = shown === "twr" ? "twr" : "wealth";
  const view = useCurrency();
  const symbol = rupeeSymbol(view);
  const benchmark = data.benchmark_label ?? "Nifty 50";
  const indexes: { name: string; pct: string | null; of: "benchmark_pct" | "second_benchmark_pct" }[] = compared
    ? [{ name: benchmark, pct: data.benchmark_twr_pct, of: "benchmark_pct" }]
    : [];
  if (compared && data.second_benchmark_label) {
    const { second_benchmark_label: name, second_benchmark_twr_pct: pct = null } = data;
    indexes.push({ name, pct, of: "second_benchmark_pct" });
  }
  const names = indexes.map((index) => index.name).join(" and ");
  const shortNames = indexes.map((index) => index.name.split(/ TRI| \(/)[0]).join(" and ");
  const series = data.twr_series;
  const name = ofType ? "Value over time" : "Net worth over time";
  const splitDateShares = data.twr_split_date_shares ?? [];
  const longSteps = data.twr_pct === null ? [] : (data.twr_long_steps ?? []);
  const build = useNetWorthOption();
  const option = useMemo(
    () => build?.(data, mode, privacy, benchmark, view, ofType) ?? (() => ({})),
    [build, data, mode, privacy, benchmark, view, ofType]
  );
  const show = (compared || byYear) && (
    <SegmentedControl<(typeof SHOWN)[number]>
      label="Show"
      size="sm"
      value={shown}
      onValueChange={setShown}
      items={[
        { value: "wealth", label: "Value" },
        ...(compared ? [{ value: "twr" as const, label: `vs ${shortNames}` }] : []),
        ...(byYear ? [{ value: "year" as const, label: "By year" }] : []),
      ]}
    />
  );
  if (byYear && shown === "year") return byYear(show);
  return (
    <div className="min-w-0">
      <LedgerChart
        title={mode === "wealth" ? name : `Growth compared with ${names}`}
        subtitle={
          mode === "wealth"
            ? `${rangeText(data.range)}${pastAmountsNote(view)}`
            : `${rangeText(data.range)} · Growth of what you invested, leaving out ${ofType ? "" : "bank money and "}when money came and went`
        }
        ariaSummary={
          mode === "wealth"
            ? `Line chart of ${ofType ? "the value" : "your net worth"} and the cost of what you invested.`
            : `Line chart of your growth and ${names}.`
        }
        height={264}
        headingLevel={2}
        themeKey={`${themeKey}-${mode}-${privacy}-${range.period}`}
        buildOption={option}
        headerExtra={
          <div className="flex flex-wrap items-center gap-1.5">
            {show}
            <PanelRange of={name} range={range} />
          </div>
        }
        emptyMessage="No values to draw for this period yet."
        tableHeaders={["Date", `Value (${symbol})`, `Cost (${symbol})`, "Growth %", ...indexes.map((index) => `${index.name} %`)]}
        tableRows={series.map((p) => [
          p.as_of,
          tableRupees(p.portfolio_value, privacy, view),
          tableRupees(p.invested, privacy, view),
          p.twr_pct !== null ? `${p.twr_pct}%` : "—",
          ...indexes.map((index) => (p[index.of] ? `${p[index.of]}%` : "—")),
        ])}
      />
      <p className="mt-1.5 text-sm text-ink-muted">
        Growth in this period (TWR) <InfoTip term="TWR" />{" "}
        <ReturnBadge kind="TWR" ratePct={data.twr_pct} annualised={data.twr_annualised} compact />
        {indexes.map(({ name, pct }) => (
          <React.Fragment key={name}>
            {" · "}
            {pct === null ? (
              `${name}: not known`
            ) : (
              <>
                {name} <ReturnBadge kind="TWR" ratePct={pct} annualised={data.twr_annualised} compact />
              </>
            )}
          </React.Fragment>
        ))}
      </p>
      {longSteps.length > 0 && (
        <p className="text-sm text-warning">
          Not measured for this period alone:{" "}
          {longSteps
            .map((s) =>
              s.next_on
                ? `${s.name}, from its value on ${formatDayMonth(s.known_on)} to ${formatDayMonth(s.next_on)}`
                : `${s.name}, without a new value since ${formatDayMonth(s.known_on)}`
            )
            .join("; ")}
          .
        </p>
      )}
      {splitDateShares.length > 0 && (
        <p className="text-sm text-warning">
          Split date needs checking, so TWR leaves out{" "}
          {splitDateShares.map((share, i) => (
            <React.Fragment key={share.instrument_id}>
              {i > 0 && ", "}
              <Button
                variant="link"
                size="sm"
                onClick={() => onNavigate("holdings", { instrumentId: share.instrument_id })}
              >
                <span className="whitespace-normal text-left">{share.name}</span>
              </Button>
            </React.Fragment>
          ))}
          .
        </p>
      )}
      {data.fd_snapshot_value && (
        <p className="text-sm text-ink-muted">
          {mode === "wealth" ? "Cost" : "Growth"} leaves out fixed deposits with only a balance.
        </p>
      )}
      {mode === "wealth" && <BankOnChart bank={data.bank} privacy={privacy} />}
    </div>
  );
};
