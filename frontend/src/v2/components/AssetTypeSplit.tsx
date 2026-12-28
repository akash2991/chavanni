import React from "react";
import type { components } from "../../api/schema";
import { DualMoney } from "../../components/money/DualMoney";
import { Money } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import type { OverviewNavigate } from "../../lib/overview";
import { digitsHidden } from "./bank/bankText";
import { ShareBar } from "./drawings";

type Row = components["schemas"]["AllocationRowDto"];
type Split = components["schemas"]["AssetTypeSplitDto"];
type Part = Split["parts"][number];
type Amounts = Pick<
  Row,
  | "market_value"
  | "unrealized_gain"
  | "unrealized_gain_pct"
  | "native_currency"
  | "native_market_value"
  | "native_unrealized_gain"
  | "native_unrealized_gain_pct"
>;

const Value: React.FC<{ of: Amounts; privacy: boolean }> = ({ of, privacy }) => (
  <DualMoney
    value={of.market_value}
    native={of.native_market_value}
    nativeCurrency={of.native_currency}
    privacy={privacy}
  />
);

export const TypeGain: React.FC<{ of: Amounts; privacy: boolean; inColumn?: boolean }> = ({
  of,
  privacy,
  inColumn = false,
}) => (
  <DualMoney
    value={of.unrealized_gain}
    native={of.native_unrealized_gain}
    nativePct={of.native_unrealized_gain_pct}
    nativeCurrency={of.native_currency}
    privacy={privacy}
    signed
    showArrow
    pct={of.unrealized_gain_pct}
    inColumn={inColumn}
    wrapPct={!inColumn}
  />
);

/** One asset type split across the family, or into one person's holdings. */
export const AssetTypeSplit: React.FC<{
  row: Row;
  split: Split;
  /** The colour of the type in the ring. */
  colour: string;
  privacy: boolean;
  onNavigate: OverviewNavigate;
  /** Opens Holdings with this type's filter, for one person or as the scope is now. */
  onOpenType: (panId?: string) => void;
}> = ({ row, split, colour, privacy, onNavigate, onOpenType }) => {
  const byPerson = split.by === "person";
  const open = (part: Part) => {
    if (part.instrument_id != null) return () => onNavigate("holdings", { instrumentId: part.instrument_id! });
    if (part.pan_id != null) return () => onOpenType(part.pan_id!);
    return null;
  };
  const share = (part: Part) => (part.share_pct === null ? "—" : `${part.share_pct}%`);
  return (
    <Card className="overflow-x-auto">
      <table className="cv-ledger-table" aria-label={`${row.label}, ${`by ${split.by}`}`}>
        <thead>
          <tr>
            <th>{{ person: "Person", account: "Account" }[split.by] ?? "Holding"}</th>
            <th className="num">Value</th>
            <th className="num hidden sm:table-cell">Share</th>
            <th className="num hidden sm:table-cell">Gain, not sold yet</th>
          </tr>
        </thead>
        <tbody>
          {split.parts.map((part) => {
            const go = open(part);
            return (
              <tr key={part.pan_id ?? part.instrument_id ?? part.label}>
                <td>
                  {go ? (
                    <Button
                      variant="link"
                      size="sm"
                      className="h-auto! min-h-7 shrink! whitespace-normal! text-left"
                      aria-label={byPerson
                          ? row.label === "Bank"
                            ? `${part.label}: open Bank`
                            : `${part.label}: open ${row.label} in Holdings`
                          : undefined}
                      onClick={go}
                    >
                      <span className="whitespace-normal">{part.label}</span>
                    </Button>
                  ) : (
                    digitsHidden(part.label, privacy)
                  )}
                  <ShareBar pct={Number(part.share_pct ?? 0)} className={colour} />
                </td>
                <td className="num font-semibold">
                  <Value of={part} privacy={privacy} />
                  <div className="text-xs font-normal sm:hidden">
                    <div className="text-ink-muted">{share(part)}</div>
                    <TypeGain of={part} privacy={privacy} />
                  </div>
                </td>
                <td className="num hidden sm:table-cell">{share(part)}</td>
                <td className="num hidden sm:table-cell">
                  <TypeGain of={part} privacy={privacy} inColumn />
                </td>
              </tr>
            );
          })}
          {split.no_owner_value && (
            <tr>
              <td>Without an owner</td>
              <td className="num font-semibold">
                <Money value={split.no_owner_value} privacy={privacy} />
              </td>
              <td className="num hidden sm:table-cell" />
              <td className="num hidden sm:table-cell" />
            </tr>
          )}
        </tbody>
        <tfoot>
          <tr>
            <td>Total</td>
            <td className="num">
              <Value of={row} privacy={privacy} />
            </td>
            <td className="num hidden sm:table-cell" />
            <td className="num hidden sm:table-cell">
              <TypeGain of={row} privacy={privacy} inColumn />
            </td>
          </tr>
        </tfoot>
      </table>
    </Card>
  );
};
