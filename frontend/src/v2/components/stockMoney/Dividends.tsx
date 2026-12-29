import React, { useMemo } from "react";
import type { components } from "../../../api/schema";
import { formatDayMonth } from "../../../lib/istDate";
import { useRangedReport } from "../../hooks/useRangedReport";
import { useRemembered } from "../../hooks/useRemembered";
import { rupeeText, useCurrency } from "../../lib/currency";
import type { StockBucket } from "../../lib/holdingsView";
import { monthLabel } from "../bank/bankShared";
import { fyLabel } from "../FlowCharts";
import { fmtCompact } from "../../lib/compact";
import { Drawing, useGroupColours } from "./Drawing";
import { bars, largest, pie, plainName, stacks, type Part } from "./drawings";
import {
  chartValue, Choice, DetailTable, GroupTable, Incomplete, PIE_OR_BARS, several, shownIn, StockMoney, StockView, ViewCard,
  type GroupRow, type ViewProps,
} from "./StockView";

type Answer = components["schemas"]["StockDividendsResponse"];
type Sums = components["schemas"]["DividendSumsDto"];
type Payment = components["schemas"]["DividendPaymentDto"];
type By = "month" | "year" | "person" | "stock";

const NAME = "Dividends";
const NO_TAX = "Your records don't say how much tax was withheld";
const idOf = (p: { pan_id: string | null; label: string }) => p.pan_id ?? p.label;

const Paid: React.FC<{ data: Answer; report: ReturnType<typeof useRangedReport<Answer>>; family: boolean; privacy: boolean }> = ({
  data, report, family, privacy,
}) => {
  const view = useCurrency();
  const { total, currency, payments } = data;
  const look = { currency, privacy };
  const choices: ReadonlyArray<readonly [By, string]> = [
    ["month", "Month"], ["year", "Year"], ...(family ? [["person", "Person"] as const] : []), ["stock", "Stock"],
  ];
  const [by, setBy] = useRemembered<By>("dividends_by", choices.map(([v]) => v), "month");
  const [drawn, setDrawn] = useRemembered<"pie" | "bars">("dividends_chart", ["pie", "bars"], "pie");
  const colours = useGroupColours(data.stocks.length);
  // India's records give no tax, and two columns of dashes say no more than one line.
  const taxed = total.tax !== null;
  const columns = taxed ? ["Before tax", "Tax", "Received"] : ["Before tax"];
  const cells = (of: Sums | Payment) => [
    <StockMoney key="gross" of={of.gross} {...look} />,
    ...(taxed
      ? [<StockMoney key="tax" of={of.tax} why={NO_TAX} {...look} />, <StockMoney key="net" of={of.net} why={NO_TAX} {...look} />]
      : []),
  ];

  /** The payments of one group, after who or what it is made of. */
  const detail = (keep: (p: Payment) => boolean, parts: { name: string; column: string; of: { key: React.Key; label: string; sums: Sums }[] } | null) => {
    const own = payments.filter(keep);
    return (
      <div className="space-y-3">
        {parts && parts.of.length > 1 && (
          <DetailTable name={parts.name} columns={[parts.column, ...columns]} rows={parts.of.map((p) => ({ key: p.key, label: p.label, cells: cells(p.sums) }))} />
        )}
        <DetailTable
          name="Payments"
          columns={["Payment", ...columns]}
          rows={own.map((p) => ({
            key: p.event_id,
            label: formatDayMonth(p.day),
            note: [by !== "stock" && p.name, family && by !== "person" && p.label, p.reinvested && "reinvested"].filter(Boolean).join(" · "),
            cells: cells(p),
          }))}
        />
      </div>
    );
  };

  const groups: (Omit<GroupRow, "cells"> & { sums: Sums })[] = {
    month: () => data.months.map((m) => ({ key: m.month, label: monthLabel(m.month), sums: m.sums, detail: () => detail((p) => p.day.startsWith(m.month), null) })),
    year: () => [...data.years].reverse().map((y) => ({
      key: y.fy, label: `${fyLabel(y.fy, data)}${y.fy === data.current_fy ? " so far" : ""}`, sums: y.sums,
      detail: () => detail((p) => p.fy === y.fy, null),
    })),
    person: () => data.people.map((who) => ({
      key: idOf(who), label: who.label, sums: who.sums,
      detail: () => detail((p) => idOf(p) === idOf(who), {
        name: "By stock", column: "Stock",
        of: data.stocks.flatMap((s) => {
          const part = s.people.find((p) => idOf(p) === idOf(who));
          return part ? [{ key: s.instrument_id, label: s.name, sums: part.sums }] : [];
        }),
      }),
    })),
    stock: () => data.stocks.map((s, i) => ({
      key: String(s.instrument_id), label: s.name, sums: s.sums, colour: colours[i],
      detail: () => detail((p) => p.instrument_id === s.instrument_id, {
        name: "By person", column: "Person", of: s.people.map((p) => ({ key: idOf(p), label: p.label, sums: p.sums })),
      }),
    })),
  }[by]();

  const build = useMemo(() => {
    const shown = shownIn(currency, view);
    if (by === "stock") {
      const parts = largest(
        data.stocks.flatMap((s): Part[] => {
          const own = chartValue(s.sums.gross, currency, view);
          const name = plainName(s.name);
          const value = own === null ? "—" : shown === "USD" ? fmtCompact(own, privacy, "USD") : rupeeText(s.sums.gross.inr!, privacy, view);
          return s.share_pct === null ? [] : [{ name, short: name, pct: Number(s.share_pct), value }];
        })
      );
      return (drawn === "pie" ? pie : bars)(parts, colours);
    }
    const amounts =
      by === "month"
        ? data.months.map((m) => ({ label: monthLabel(m.month), sums: m.sums }))
        : by === "year"
          ? [...data.years].reverse().map((y) => ({ label: y.fy, sums: y.sums }))
          : data.people.map((p) => ({ label: p.label, sums: p.sums }));
    const found = amounts.map((a) => ({ label: a.label, total: a.sums.count === 0 ? null : chartValue(a.sums.gross, currency, view) }));
    return stacks(found, [{ name: "Before tax", values: found.map((f) => f.total), colour: (t) => t.main }], { currency: shown, privacy });
  }, [by, drawn, data, colours, currency, view, privacy]);

  const months = data.months_counted ?? 0;
  const about = [
    `The average a month is the total before tax divided by ${several(months, "calendar month")}, with this month and months that had no dividend. It starts no earlier than your first dividend.`,
    "The average a year is 12 times that, once there are 12 months.",
    ...(total.reinvested > 0 ? [`${several(total.reinvested, "dividend")} bought more shares instead of arriving as cash.`] : []),
  ];
  const missing = [
    taxed && total.tax_unknown > 0 && `Tax not on record for ${several(total.tax_unknown, "payment")}: not in tax or received`,
    data.without_amount > 0 && `No amount on record for ${several(data.without_amount, "dividend")}: in no figure`,
  ].filter(Boolean);
  return (
    <>
      <ViewCard
        name={NAME}
        about={about}
        top={{
          name: "Average a month",
          value: <StockMoney of={data.average_month?.gross} {...look} />,
          note: data.average_year && <><StockMoney of={data.average_year.gross} {...look} /> a year</>,
          facts: [
            { name: "Total before tax", value: <StockMoney of={total.count ? total.gross : null} {...look} /> },
            { name: "Tax withheld", value: <StockMoney of={total.tax} why={NO_TAX} {...look} />, note: total.count > 0 && !taxed && "Not in your records" },
          ],
        }}
        choices={
          <>
            <Choice label="Group dividends by" value={by} onChange={setBy} items={choices} />
            {by === "stock" && <Choice label="Draw dividends as" value={drawn} onChange={setDrawn} items={PIE_OR_BARS} />}
          </>
        }
        range={report}
      >
        {total.count === 0 ? (
          <p className="text-sm text-ink-muted">No dividend was paid in this period.</p>
        ) : (
          <Drawing build={build} summary={`Chart of dividends before tax by ${by}. The table below has every figure.`} />
        )}
      </ViewCard>
      {missing.length > 0 && <Incomplete>{missing.join(" · ")}</Incomplete>}
      {total.count > 0 && (
        <GroupTable
          key={by}
          name={NAME}
          columns={[choices.find(([v]) => v === by)![1], ...columns]}
          rows={groups.filter((g) => g.sums.count > 0).map(({ sums, ...g }) => ({ ...g, cells: cells(sums) }))}
          total={cells(total)}
        />
      )}
    </>
  );
};

/** Dividends on shares and ETFs by month, year, person or stock, with what they come to on average. */
export const Dividends: React.FC<ViewProps & { bucket: StockBucket }> = ({ panId, bucket, refreshToken, privacy }) => {
  const qs = new URLSearchParams({ bucket });
  if (panId) qs.set("pan_id", panId);
  const report = useRangedReport<Answer>("stock_dividends", `/api/stock-dividends?${qs}`, refreshToken);
  return (
    <StockView name={NAME} report={report}>
      {(data) => <Paid data={data} report={report} family={!panId} privacy={privacy} />}
    </StockView>
  );
};
