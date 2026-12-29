import React from "react";
import type { components } from "../../api/schema";
import { QualityBadge } from "../common/QualityBadge";
import { Money } from "../money/Money";
import { chartSwatches, fmtCompactInr } from "../../lib/overview";
import { Card } from "../ui";

type OverviewResponse = components["schemas"]["OverviewResponse"];

export const OverviewAllocationTable: React.FC<{
  data: OverviewResponse;
  privacy: boolean;
}> = ({ data, privacy }) => {
  return (
          <section className="space-y-2">
            <h2 className="text-lg font-semibold tracking-tight">Asset allocation summary</h2>
            <Card className="overflow-x-auto" tabIndex={0}>
              <table className="cv-ledger-table">
                <thead>
                  <tr>
                    <th>Bucket</th>
                    <th className="num hidden md:table-cell">Invested</th>
                    <th className="num">Current value</th>
                    <th className="num hidden md:table-cell">Weight</th>
                    <th className="num hidden md:table-cell">Unrealized gain</th>
                  </tr>
                </thead>
                <tbody>
                  {data.allocation_rows.map((row, idx) => {
                    const hasUnknownCost = row.cost_unknown_count > 0;
                    const unknownVal =
                      row.cost_unknown_value !== null && row.cost_unknown_value !== undefined
                        ? fmtCompactInr(Number(row.cost_unknown_value), privacy)
                        : null;
                    const reasons = row.quality?.reasons ?? [];
                    const isFdSnapshotOnly =
                      reasons.some((r) => r.code === "fd_snapshot_only") &&
                      !reasons.some(
                        (r) =>
                          r.code === "cost_unknown" ||
                          r.code === "provident_invested_unknown"
                      );
                    const excludedNote = hasUnknownCost
                      ? unknownVal
                        ? isFdSnapshotOnly
                          ? `Leaves out ${unknownVal} of FD snapshot balance from invested and gain`
                          : `Leaves out ${unknownVal} with unknown cost from invested and gain`
                        : `${row.cost_unknown_count} ${
                            row.cost_unknown_count === 1 ? "holding" : "holdings"
                          } left out of invested and gain`
                      : null;
                    return (
                    <tr key={row.label}>
                      <td className="font-semibold">
                        <span className="inline-flex items-center gap-2">
                          <span
                            className={`w-2 h-2 rounded-full shrink-0 ${chartSwatches[idx % chartSwatches.length]}`}
                          />
                          <span>{row.label}</span>
                        </span>
                        <div className="pl-4 text-xs font-normal text-ink-muted md:hidden">
                          {row.pct !== null ? `${row.pct}%` : "—"}{" "}
                          <QualityBadge
                            quality={row.quality}
                            subject={`${row.label} allocation`}
                            compact
                          />
                        </div>
                        {excludedNote && (
                          <div className="pl-4 text-xs font-normal text-ink-muted">
                            {excludedNote}
                          </div>
                        )}
                      </td>
                      <td className="num hidden md:table-cell">
                        <span className="inline-flex items-center justify-end gap-1 flex-wrap">
                          <QualityBadge
                            quality={row.quality}
                            subject={`${row.label} allocation`}
                            compact
                          />
                          <Money value={row.cost_basis} privacy={privacy} />
                        </span>
                      </td>
                      <td className="num font-semibold">
                        <Money value={row.market_value} privacy={privacy} />
                        <div className="text-xs font-normal md:hidden">
                          <Money
                            value={row.unrealized_gain}
                            privacy={privacy}
                            signed
                            showArrow
                            pct={row.unrealized_gain_pct}
                          />
                          {hasUnknownCost && row.unrealized_gain !== null && (
                            <div className="text-2xs font-normal text-ink-muted">
                              Costed holdings only
                            </div>
                          )}
                        </div>
                      </td>
                      <td className="num hidden md:table-cell">{row.pct !== null ? `${row.pct}%` : "—"}</td>
                      <td className="num hidden md:table-cell">
                        <Money
                          value={row.unrealized_gain}
                          privacy={privacy}
                          signed
                          showArrow
                          pct={row.unrealized_gain_pct}
                          inColumn
                        />
                        {hasUnknownCost && row.unrealized_gain !== null && (
                          <div className="text-2xs font-normal text-ink-muted">
                            Costed holdings only
                          </div>
                        )}
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
                <tfoot>
                  <tr>
                    <td>Total</td>
                    <td className="num hidden md:table-cell">
                      <Money value={data.total_invested} privacy={privacy} />
                    </td>
                    <td className="num">
                      <Money value={data.net_worth} privacy={privacy} />
                      <div className="text-xs font-normal md:hidden">
                        <Money
                          value={data.total_gain}
                          privacy={privacy}
                          signed
                          showArrow
                          pct={data.total_gain_pct}
                        />
                      </div>
                    </td>
                    <td className="num hidden md:table-cell">{Number(data.net_worth ?? 0) > 0 ? "100.0%" : "—"}</td>
                    <td className="num hidden md:table-cell">
                      <Money
                        value={data.total_gain}
                        privacy={privacy}
                        signed
                        showArrow
                        pct={data.total_gain_pct}
                        inColumn
                      />
                    </td>
                  </tr>
                  {Number(data.bonus_stripping_adjustment ?? "0") > 0 && (
                    <tr>
                      <td colSpan={5} className="text-sm font-normal text-ink-muted">
                        Unrealized gain includes a bonus-stripping tax adjustment of{" "}
                        <Money value={data.bonus_stripping_adjustment} privacy={privacy} /> added to
                        bonus units' cost; invested stays what was paid.
                      </td>
                    </tr>
                  )}
                  <tr>
                    <td colSpan={5} className="text-sm font-normal">
                      <QualityBadge
                        quality={data.invested_quality}
                        subject="Asset allocation total"
                        compact
                      />
                    </td>
                  </tr>
                </tfoot>
              </table>
            </Card>
          </section>
  );
};
