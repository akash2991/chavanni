import React, { useState } from "react";
import type { components } from "../../api/schema";
import { QualityBadge } from "../../components/common/QualityBadge";
import { Money } from "../../components/money/Money";
import { Badge, Button, Card } from "../../components/ui";
import { formatDayMonth } from "../../lib/istDate";
import { BANK_ACCOUNTS, CASH_IN_HAND, US_WALLET } from "../lib/assetTypes";
import { useCurrency } from "../lib/currency";
import type { OverviewNavigate } from "../lib/navigate";
import { AssetTypeSplit } from "./AssetTypeSplit";
import { digitsHidden } from "./bank/bankText";
import { ShareBar } from "./drawings";
import { GainLeavesOut, TypeGain, TypeValue } from "./TypeAmounts";
import { UpdatedOn } from "./UpdatedOn";

type Row = components["schemas"]["AllocationRowDto"];
type Made = components["schemas"]["ExposureDto"];
type Part = Made["parts"][number];

/** Holdings of one part shown at first. */
const FEW = 5;

const share = (of: { share_pct: string | null }) => (of.share_pct === null ? "—" : `${of.share_pct}%`);

/** An asset by how it is held, each with its holdings under it. */
const HeldAs: React.FC<{
  row: Row;
  parts: Part[];
  /** Parts that also have a total together, before the others. */
  group: Made["group"];
  colour: string;
  privacy: boolean;
  onNavigate: OverviewNavigate;
}> = ({ row, parts, group, colour, privacy, onNavigate }) => {
  const [whole, setWhole] = useState<string[]>([]);
  const view = useCurrency();
  // One part is the whole: its line has the total and the gain, so there is no total to repeat below.
  const only = parts.length === 1 && !group;
  return (
    <Card className="overflow-x-auto">
      <table className="cv-ledger-table" aria-label={`${row.label}, by investment type`}>
        <thead>
          <tr>
            <th>Held as</th>
            <th className="num">Value</th>
            <th className="num hidden sm:table-cell">Share</th>
            <th className="num hidden sm:table-cell">Gain, not sold yet</th>
          </tr>
        </thead>
        {group && (
          <tbody>
            <tr>
              <th scope="rowgroup" className="border-b! border-rule! bg-transparent! py-2! text-left text-md! font-semibold!">
                {group.label}
              </th>
              <td className="num text-md font-semibold">
                <Money value={group.market_value} privacy={privacy} />
                <div className="text-xs font-normal text-ink-muted sm:hidden">{share(group)}</div>
              </td>
              <td className="num hidden font-semibold sm:table-cell">{share(group)}</td>
              <td className="hidden sm:table-cell" />
            </tr>
          </tbody>
        )}
        {parts.map((part) => {
          const inGroup = group?.parts.includes(part.label);
          // Money in a bank or in hand has no gain, which isn't the same as one that isn't known.
          const noGain = part.label === BANK_ACCOUNTS || part.label === CASH_IN_HAND;
          // A single holding has its own just below.
          const gain = only && !noGain && part.holdings.length > 1;
          const all = whole.includes(part.label);
          const more = part.holdings.length - FEW;
          // Said once where it is true of every holding.
          const note = part.holdings.length > 1 && part.holdings.every((h) => h.note === part.holdings[0].note) ? part.holdings[0].note : null;
          return (
            <tbody key={part.label}>
              <tr>
                <th scope="rowgroup" className={`border-b! border-rule! bg-transparent! ${inGroup ? "pl-6!" : ""} py-2! text-left text-sm! font-semibold! whitespace-normal!`}>
                  <span className="flex flex-wrap items-center gap-x-3">
                    {part.label}
                    {part.quality && <QualityBadge quality={part.quality} subject={part.label} compact />}
                    {part.label === BANK_ACCOUNTS && (
                      <Button variant="link" size="sm" className="font-normal" onClick={() => onNavigate("bank")}>
                        Open Bank →
                      </Button>
                    )}
                  </span>
                  <ShareBar pct={Number(part.share_pct ?? 0)} className={colour} />
                  {/* A balance is only as good as its date. Each bank account has its own. */}
                  {part.label === US_WALLET && <UpdatedOn of="investment_types" id={part.label} subject={part.label} />}
                  {note && <p className="pt-1 text-xs font-normal text-warning">{note}</p>}
                </th>
                <td className="num font-semibold">
                  <TypeValue of={part} privacy={privacy} />
                  {/* The shares and the total are in rupees, which dollars alone can't be compared with. */}
                  {part.native_market_value !== null && part.market_value !== null && view.choice === "original" && (
                    <div className="text-xs font-normal text-ink-muted">
                      <Money value={part.market_value} privacy={privacy} keepCurrency />
                    </div>
                  )}
                  <div className="text-xs font-normal text-ink-muted sm:hidden">{share(part)}</div>
                  {gain && (
                    <div className="text-xs font-normal sm:hidden">
                      <TypeGain of={row} privacy={privacy} />
                      <GainLeavesOut of={row} privacy={privacy} />
                    </div>
                  )}
                </td>
                <td className="num hidden font-semibold sm:table-cell">{share(part)}</td>
                <td className="num hidden sm:table-cell">
                  {gain && (
                    <>
                      <TypeGain of={row} privacy={privacy} inColumn />
                      <GainLeavesOut of={row} privacy={privacy} />
                    </>
                  )}
                </td>
              </tr>
              {(all || more <= 1 ? part.holdings : part.holdings.slice(0, FEW)).map((h, i) => (
                <tr key={i}>
                  <td className={`${inGroup ? "pl-9!" : "pl-6!"} whitespace-normal!`}>
                    {h.instrument_id != null ? (
                      <Button
                        variant="link"
                        size="sm"
                        className="h-auto! min-h-7 shrink! whitespace-normal! text-left"
                        onClick={() => onNavigate("holdings", { instrumentId: h.instrument_id! })}
                      >
                        <span className="whitespace-normal">{h.label}</span>
                      </Button>
                    ) : (
                      digitsHidden(h.label, privacy)
                    )}
                    {h.bank_account_id != null && (
                      <UpdatedOn
                        of="bank_accounts"
                        id={h.bank_account_id}
                        subject={digitsHidden(h.label, privacy)}
                        fallback={
                          h.as_of && (
                            <p className="text-xs text-ink-muted">
                              Updated {formatDayMonth(h.as_of)} {h.old && <Badge>Old</Badge>}
                            </p>
                          )
                        }
                      />
                    )}
                    {h.bank_account_id == null && h.as_of && (
                      <p className="text-xs text-ink-muted">Entered for {formatDayMonth(h.as_of)}</p>
                    )}
                    {h.note && !note && <p className="text-xs text-warning">{h.note}</p>}
                  </td>
                  <td className="num">
                    <TypeValue of={h} privacy={privacy} />
                    <div className="text-xs sm:hidden">
                      <div className="text-ink-muted">{share(h)}</div>
                      {!noGain && <TypeGain of={h} privacy={privacy} />}
                    </div>
                  </td>
                  <td className="num hidden sm:table-cell">{share(h)}</td>
                  <td className="num hidden sm:table-cell">
                    {!noGain && <TypeGain of={h} privacy={privacy} inColumn />}
                  </td>
                </tr>
              ))}
              {more > 1 && (
                <tr>
                  <td colSpan={4} className="pl-6!">
                    <Button
                      variant="link"
                      size="sm"
                      aria-expanded={all}
                      aria-label={`${part.label}: ${all ? "show fewer" : `show ${more} more`}`}
                      onClick={() => setWhole(all ? whole.filter((l) => l !== part.label) : [...whole, part.label])}
                    >
                      {all ? "Show fewer" : `Show ${more} more`}
                    </Button>
                  </td>
                </tr>
              )}
            </tbody>
          );
        })}
        {!only && (
          <tfoot>
            <tr>
              <td>Total</td>
              <td className="num">
                <TypeValue of={row} privacy={privacy} />
              </td>
              <td className="num hidden sm:table-cell" />
              <td className="num hidden sm:table-cell">
                <TypeGain of={row} privacy={privacy} inColumn />
                <GainLeavesOut of={row} privacy={privacy} />
              </td>
            </tr>
          </tfoot>
        )}
      </table>
    </Card>
  );
};

/** What an investment type holds. One asset is a sentence, not a table. */
const Holds: React.FC<{ row: Row; parts: Part[]; colour: string; privacy: boolean }> = ({
  row,
  parts,
  colour,
  privacy,
}) =>
  parts.length === 1 ? (
    parts[0].label !== row.label && (
      <p className="text-sm text-ink-muted">
        By asset type: all of it is <span className="font-semibold text-ink">{parts[0].label}</span>.
      </p>
    )
  ) : (
    <Card className="p-3">
      <ul
        aria-label={`${row.label}, by asset`}
        className="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-[repeat(auto-fit,minmax(12rem,1fr))]"
      >
        {parts.map((part) => (
          <li key={part.label} className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
              <span>{part.label}</span>
              <span className="tabular-nums text-ink-muted">{share(part)}</span>
            </div>
            <div className="font-semibold">
              <TypeValue of={part} privacy={privacy} />
            </div>
            <ShareBar pct={Number(part.share_pct ?? 0)} className={colour} />
          </li>
        ))}
      </ul>
    </Card>
  );

/** What a pressed type or asset is made of. */
const TypeDetail: React.FC<{
  row: Row;
  made: Made;
  /** Its colour in the ring. */
  colour: string;
  privacy: boolean;
  onNavigate: OverviewNavigate;
  onOpenType: (panId?: string) => void;
}> = ({ row, made, colour, privacy, onNavigate, onOpenType }) =>
  made.split ? (
    <>
      <Holds row={row} parts={made.parts} colour={colour} privacy={privacy} />
      <AssetTypeSplit
        row={row}
        split={made.split}
        colour={colour}
        privacy={privacy}
        onNavigate={onNavigate}
        onOpenType={onOpenType}
      />
    </>
  ) : (
    <HeldAs row={row} parts={made.parts} group={made.group} colour={colour} privacy={privacy} onNavigate={onNavigate} />
  );

export default TypeDetail;
