import React from "react";
import type { components } from "../../api/schema";
import { DualMoney } from "../../components/money/DualMoney";
import { Button, Card } from "../../components/ui";
import type { OverviewNavigate } from "../../lib/overview";
import { ShareBar } from "./drawings";

type Holding = components["schemas"]["OverviewHoldingDto"];

const Gain: React.FC<{ holding: Holding; privacy: boolean }> = ({ holding, privacy }) => (
  <DualMoney
    value={holding.unrealized_gain}
    native={holding.native_unrealized_gain}
    nativePct={holding.native_unrealized_gain_pct}
    nativeCurrency={holding.native_currency}
    privacy={privacy}
    signed
    showArrow
    pct={holding.unrealized_gain_pct}
    wrapPct
    className="justify-end"
  />
);

/** A short list of holdings: the largest, or those up or down the most. */
export const HoldingList: React.FC<{
  title: string;
  empty: string;
  holdings: Holding[];
  /** Draw each holding's size beside the largest one. */
  bars?: boolean;
  privacy: boolean;
  onNavigate: OverviewNavigate;
}> = ({ title, empty, holdings, bars = false, privacy, onNavigate }) => {
  const largest = Math.max(...holdings.map((h) => Number(h.weight_pct ?? 0)), 0);
  return (
    <section className="min-w-0 space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
      <Card className="overflow-x-auto">
        {holdings.length === 0 ? (
          <p className="px-3 py-2 text-sm text-ink-muted">{empty}</p>
        ) : (
          <table className="cv-ledger-table" aria-label={title}>
            <thead>
              <tr>
                <th>Holding</th>
                <th className="num">Value</th>
                <th className="num hidden sm:table-cell">Gain, not sold yet</th>
              </tr>
            </thead>
            <tbody>
              {holdings.map((h) => (
                <tr key={h.instrument_id}>
                  <td>
                    <Button
                      variant="link"
                      size="sm"
                      className="h-auto! min-h-7 shrink! whitespace-normal! text-left"
                      onClick={() => onNavigate("holdings", { instrumentId: h.instrument_id })}
                    >
                      <span className="whitespace-normal">{h.name}</span>
                    </Button>
                    {h.pending_bonus_note && (
                      <div className="text-xs text-warning">{h.pending_bonus_note}</div>
                    )}
                    {bars && largest > 0 && <ShareBar pct={(Number(h.weight_pct ?? 0) / largest) * 100} />}
                  </td>
                  <td className="num">
                    <DualMoney
                      value={h.market_value}
                      native={h.native_market_value}
                      nativeCurrency={h.native_currency}
                      privacy={privacy}
                    />
                    <div className="whitespace-nowrap text-xs text-ink-muted">{h.weight_pct}% of the total</div>
                    <div className="text-xs sm:hidden">
                      <Gain holding={h} privacy={privacy} />
                    </div>
                  </td>
                  <td className="num hidden sm:table-cell">
                    <Gain holding={h} privacy={privacy} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </section>
  );
};
