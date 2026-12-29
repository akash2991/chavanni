import type { ColumnDef } from "@tanstack/react-table";
import React, { useContext, useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { LedgerTable } from "../common/LedgerTable";
import { Money } from "../money/Money";
import { Badge, Card, type Tone } from "../ui";
import { ChevronDown } from "../ui/icons";
import { instrumentKindLabel } from "../../lib/labels";

type LookThroughResponse = components["schemas"]["LookThroughResponse"];
type FundLookThroughDto = components["schemas"]["FundLookThroughDto"];

function statusTone(status: string): Tone {
  if (status === "covered") {
    return "gain";
  }
  if (status === "partial") {
    return "highlight";
  }
  return "warning";
}

function hasFundDetails(f: FundLookThroughDto): boolean {
  return (f.top_holdings?.length ?? 0) > 0 || (f.sector_breakdown?.length ?? 0) > 0;
}

const FundExpandContext = React.createContext<{
  isRowOpen: (f: FundLookThroughDto) => boolean;
  toggleRow: (f: FundLookThroughDto) => void;
}>({
  isRowOpen: () => false,
  toggleRow: () => {},
});

const FundExpandButton: React.FC<{ row: FundLookThroughDto }> = ({ row }) => {
  const { isRowOpen, toggleRow } = useContext(FundExpandContext);
  const isExpanded = isRowOpen(row);
  const detailsId = `fund-details-${row.instrument_id}`;
  return (
    <button
      type="button"
      aria-expanded={isExpanded}
      aria-controls={isExpanded ? detailsId : undefined}
      onClick={() => toggleRow(row)}
      className="flex items-start gap-1.5 text-left font-semibold text-ink hover:text-accent rounded-item cursor-pointer"
    >
      <ChevronDown
        aria-hidden
        className={`size-3.5 mt-1 shrink-0 text-ink-muted motion-slide motion-reduce:transition-none ${
          isExpanded ? "rotate-180" : "-rotate-90"
        }`}
      />
      <span>{row.name}</span>
    </button>
  );
};

/** Fund and ETF disclosure table, including each fund's "not in shares" part and drill-down. */
export const FundLookThroughTable: React.FC<{ data: LookThroughResponse; privacy: boolean }> = ({ data, privacy }) => {
  const [expandedKey, setExpandedKey] = useState<string | null>(null);

  const rowKey = (f: FundLookThroughDto) => String(f.instrument_id);
  const isRowOpen = (f: FundLookThroughDto) =>
    expandedKey === rowKey(f) && hasFundDetails(f);
  const toggleRow = (f: FundLookThroughDto) => {
    if (!hasFundDetails(f)) return;
    const key = rowKey(f);
    setExpandedKey((prev) => (prev === key ? null : key));
  };

  const fundColumns = useMemo<ColumnDef<FundLookThroughDto, unknown>[]>(
    () => [
      {
        accessorKey: "name",
        header: "Fund / ETF",
        cell: ({ row }) => {
          const canExpand = hasFundDetails(row.original);
          return (
            <div>
              {canExpand ? (
                <FundExpandButton row={row.original} />
              ) : (
                <div className="font-semibold">{row.original.name}</div>
              )}
              <div className={`font-mono-figure text-xs text-ink-muted ${canExpand ? "pl-5" : ""}`}>
                <span className="font-mono-code">{row.original.isin ?? "No ISIN"}</span> · {instrumentKindLabel(row.original.kind)}
              </div>
            </div>
          );
        },
      },
      {
        accessorKey: "asset_class",
        header: "Class",
        cell: ({ row }) => (
          <span className="text-sm">{row.original.asset_class}</span>
        ),
      },
      {
        id: "market_value",
        accessorFn: (r) => (r.market_value === null ? -1 : Number(r.market_value)),
        header: "Market Value",
        cell: ({ row }) => (
          <Money value={row.original.market_value} privacy={privacy} decimals={2} />
        ),
      },
      {
        accessorKey: "status",
        header: "Looks through",
        cell: ({ row }) => (
          <div className="space-y-0.5">
            <Badge tone={statusTone(row.original.status)}>
              {row.original.status === "covered"
                ? "Covered"
                : row.original.status === "partial"
                ? "Partial"
                : "Uncovered"}
            </Badge>
            {row.original.status !== "covered" && row.original.reason_label && (
              <div className="text-xs text-ink-muted max-w-[240px] leading-snug">
                {row.original.reason_label}
                {row.original.reason_detail ? ` — ${row.original.reason_detail}` : ""}
              </div>
            )}
          </div>
        ),
      },
      {
        accessorKey: "disclosure_month",
        header: "Disclosure",
        cell: ({ row }) => (
          <span className="font-mono-figure text-xs">
            {row.original.disclosure_month ?? "—"}
          </span>
        ),
      },
      {
        id: "listed_weight_pct",
        accessorFn: (r) => (r.listed_weight_pct === null ? -1 : Number(r.listed_weight_pct)),
        header: "Listed %",
        cell: ({ row }) => (
          <span>{row.original.listed_weight_pct !== null ? `${row.original.listed_weight_pct}%` : "—"}</span>
        ),
      },
      {
        id: "share_weight_pct",
        accessorFn: (r) => (r.share_weight_pct === null ? -1 : Number(r.share_weight_pct)),
        header: "Shares %",
        cell: ({ row }) => (
          <span>{row.original.share_weight_pct !== null ? `${row.original.share_weight_pct}%` : "—"}</span>
        ),
      },
      {
        id: "not_in_shares",
        accessorFn: (r) =>
          r.not_in_shares_value === null ? -1 : Number(r.not_in_shares_value),
        header: "Not in shares (listed)",
        cell: ({ row }) => (
          <div className="text-right">
            {row.original.not_in_shares_value !== null ? (
              <>
                <Money value={row.original.not_in_shares_value} privacy={privacy} decimals={2} />
                <div className="text-xs text-ink-muted">
                  {row.original.not_in_shares_weight_pct}% of the fund
                </div>
                {row.original.trust_units_value !== null &&
                  Number(row.original.trust_units_value) > 0 && (
                    <div className="text-xs text-ink-muted">
                      incl. trust units{" "}
                      <Money
                        value={row.original.trust_units_value}
                        privacy={privacy}
                        decimals={2}
                      />{" "}
                      ({row.original.trust_units_weight_pct}%)
                    </div>
                  )}
              </>
            ) : (
              "—"
            )}
          </div>
        ),
      },
    ],
    [privacy]
  );

  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">
          Fund &amp; ETF look-through ({data.funds.length})
        </h2>
        <span className="text-xs text-ink-muted">
          Disclosure month per fund and the rest not in shares
        </span>
      </div>
      <FundExpandContext.Provider value={{ isRowOpen, toggleRow }}>
        <LedgerTable
          data={data.funds}
          columns={fundColumns}
          searchPlaceholder="Search fund, class, disclosure month or reason…"
          numericColumnIds={[
            "market_value",
            "listed_weight_pct",
            "share_weight_pct",
            "not_in_shares",
          ]}
          getRowId={rowKey}
          isRowExpanded={isRowOpen}
          renderExpandedRow={(f) => {
            const topHoldings = f.top_holdings ?? [];
            const sectorBreakdown = f.sector_breakdown ?? [];
            return (
              <div
                id={`fund-details-${f.instrument_id}`}
                className="py-2.5 px-3 space-y-2"
                data-testid="fund-drilldown"
              >
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                  {topHoldings.length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-xs label-case tracking-wider font-semibold text-ink-muted">
                        Top holdings{" "}
                        <span className="normal-case tracking-normal font-normal">
                          {f.stocks_count > topHoldings.length
                            ? `(Top ${topHoldings.length} of ${f.stocks_count} · % of fund)`
                            : `(${topHoldings.length} · % of fund)`}
                        </span>
                      </div>
                      <ul className="space-y-1.5 text-sm">
                        {topHoldings.map((h, idx) => (
                          <li
                            key={`${h.isin ?? "no-isin"}-${h.name}-${idx}`}
                            className="flex items-start justify-between gap-x-3"
                          >
                            <div className="min-w-0 flex-1">
                              <div className="text-ink break-words leading-snug">{h.name}</div>
                              <div className="text-xs text-ink-muted break-words">
                                {h.sector}
                                {h.isin ? (
                                  <span className="font-mono-code"> · {h.isin}</span>
                                ) : (
                                  " · No ISIN"
                                )}
                              </div>
                            </div>
                            <span className="shrink-0 tabular-nums whitespace-nowrap">
                              <span className="font-semibold">
                                <Money value={h.value} privacy={privacy} decimals={2} />
                              </span>{" "}
                              <span className="text-xs text-ink-muted">({h.weight_pct}%)</span>
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {sectorBreakdown.length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-xs label-case tracking-wider font-semibold text-ink-muted">
                        Sector mix{" "}
                        <span className="normal-case tracking-normal font-normal">
                          (Disclosed shares · % of fund)
                        </span>
                      </div>
                      <ul className="space-y-1.5 text-sm">
                        {sectorBreakdown.map((s) => (
                          <li key={s.label} className="space-y-1">
                            <div className="flex items-start justify-between gap-x-3">
                              <span className="min-w-0 flex-1 text-ink break-words leading-snug">
                                {s.label}
                              </span>
                              <span className="shrink-0 tabular-nums whitespace-nowrap">
                                <span className="font-semibold">
                                  <Money value={s.value} privacy={privacy} decimals={2} />
                                </span>{" "}
                                <span className="text-xs text-ink-muted">({s.pct}%)</span>
                              </span>
                            </div>
                            <div className="h-1.5 rounded-full bg-surface-track overflow-hidden">
                              <div
                                className="h-full"
                                style={{
                                  width: `${Math.min(100, Math.max(0, Number(s.pct)))}%`,
                                  backgroundColor: "var(--cv-accent)",
                                }}
                              />
                            </div>
                          </li>
                        ))}
                      </ul>
                      {f.not_in_shares_value !== null && Number(f.not_in_shares_value) > 0 && (
                        <div className="pt-1 text-xs text-ink-muted">
                          Not in shares:{" "}
                          <Money value={f.not_in_shares_value} privacy={privacy} decimals={2} />{" "}
                          ({f.not_in_shares_weight_pct}% of fund)
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            );
          }}
          renderCards={(rows) => (
            <Card className="divide-y divide-rule" data-testid="fund-lookthrough-cards">
              {rows.length === 0 ? (
                <div className="p-4 text-center text-sm text-ink-muted">No matching records.</div>
              ) : (
                rows.map((f) => {
                  const topHoldings = f.top_holdings ?? [];
                  const sectorBreakdown = f.sector_breakdown ?? [];
                  return (
                    <article key={rowKey(f)} className="px-3 py-2.5 text-sm">
                      <details>
                        <summary className="flex cursor-pointer list-none items-center gap-2 [&::-webkit-details-marker]:hidden">
                          <div className="min-w-0 flex-1">
                            <div className="flex items-start justify-between gap-3 font-semibold">
                              <span className="min-w-0 break-words">{f.name}</span>
                              <span className="shrink-0 tabular-nums">
                                <Money value={f.market_value} privacy={privacy} decimals={2} />
                              </span>
                            </div>
                            <div className="mt-1 flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-xs text-ink-muted">
                              <span className="inline-flex flex-wrap items-center gap-1.5">
                                <Badge tone={statusTone(f.status)}>
                                  {f.status === "covered"
                                    ? "Covered"
                                    : f.status === "partial"
                                    ? "Partial"
                                    : "Uncovered"}
                                </Badge>
                                <span>
                                  {f.asset_class} · {instrumentKindLabel(f.kind)}
                                </span>
                              </span>
                              <span className="font-mono-figure">
                                {f.disclosure_month ?? "—"}
                                {f.share_weight_pct !== null ? ` · ${f.share_weight_pct}% shares` : ""}
                              </span>
                            </div>
                          </div>
                          <ChevronDown
                            aria-hidden
                            className="size-3.5 shrink-0 text-ink-muted motion-slide motion-reduce:transition-none [details[open]>summary>&]:rotate-180"
                          />
                        </summary>
                        <div className="mt-2 space-y-2 text-xs text-ink-muted">
                          <div className="space-y-0.5">
                            <div>
                              <span className="font-mono-code">{f.isin ?? "No ISIN"}</span>
                              {f.listed_weight_pct !== null && (
                                <span> · Listed {f.listed_weight_pct}%</span>
                              )}
                              {f.share_weight_pct !== null && (
                                <span> · Shares {f.share_weight_pct}%</span>
                              )}
                            </div>
                            {f.not_in_shares_value !== null && (
                              <div>
                                Not in shares:{" "}
                                <Money
                                  value={f.not_in_shares_value}
                                  privacy={privacy}
                                  decimals={2}
                                />{" "}
                                ({f.not_in_shares_weight_pct}% of fund)
                                {f.trust_units_value !== null &&
                                  Number(f.trust_units_value) > 0 && (
                                    <span>
                                      {" "}· incl. trust units{" "}
                                      <Money
                                        value={f.trust_units_value}
                                        privacy={privacy}
                                        decimals={2}
                                      />{" "}
                                      ({f.trust_units_weight_pct}%)
                                    </span>
                                  )}
                              </div>
                            )}
                          </div>

                          {f.status !== "covered" && f.reason_label && (
                            <div className="break-words leading-snug">
                              <span className="font-semibold text-ink">{f.reason_label}</span>
                              {f.reason_detail ? ` — ${f.reason_detail}` : ""}
                            </div>
                          )}

                          {topHoldings.length > 0 && (
                            <div className="space-y-1">
                              <div className="font-semibold text-ink-muted">
                                Top holdings{" "}
                                {f.stocks_count > topHoldings.length
                                  ? `(${topHoldings.length} of ${f.stocks_count})`
                                  : `(${topHoldings.length})`}
                              </div>
                              <ul className="space-y-1 pt-0.5 text-ink">
                                {topHoldings.map((h, idx) => (
                                  <li
                                    key={`${h.isin ?? "no-isin"}-${h.name}-${idx}`}
                                    className="flex items-start justify-between gap-x-3 gap-y-0.5"
                                  >
                                    <span className="min-w-0 flex-1 break-words leading-snug">
                                      {h.name}
                                    </span>
                                    <span className="shrink-0 tabular-nums whitespace-nowrap">
                                      <Money value={h.value} privacy={privacy} decimals={2} />{" "}
                                      <span className="text-ink-muted">({h.weight_pct}%)</span>
                                    </span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}

                          {sectorBreakdown.length > 0 && (
                            <div className="space-y-1">
                              <div className="font-semibold text-ink-muted">Sector mix</div>
                              <ul className="space-y-1 pt-0.5 text-ink">
                                {sectorBreakdown.map((s) => (
                                  <li
                                    key={s.label}
                                    className="flex items-start justify-between gap-x-3 gap-y-0.5"
                                  >
                                    <span className="min-w-0 flex-1 break-words leading-snug">
                                      {s.label}
                                    </span>
                                    <span className="shrink-0 tabular-nums whitespace-nowrap">
                                      <Money value={s.value} privacy={privacy} decimals={2} />{" "}
                                      <span className="text-ink-muted">({s.pct}%)</span>
                                    </span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      </details>
                    </article>
                  );
                })
              )}
            </Card>
          )}
        />
      </FundExpandContext.Provider>
    </section>
  );
};
