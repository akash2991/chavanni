import React from "react";
import type { components } from "../../api/schema";
import { ShortMoney } from "./money/ShortMoney";
import { Card } from "../../components/ui";
import { ShareBar } from "./drawings";

type OverviewResponse = components["schemas"]["OverviewResponse"];
type Slice = components["schemas"]["BreakdownSliceDto"];

/** Why there is no company size to show, and what brings it. */
function noSizes(data: OverviewResponse): string {
  if (!data.market_cap_eligible_count) return "No shares or share funds under this filter.";
  if (
    data.market_cap_unpriced_count > 0 &&
    data.market_cap_unpriced_count === data.market_cap_rate_missing_count
  ) {
    return "Exchange rates are missing. Enter them in Settings.";
  }
  return "Not known yet. Sync feeds brings prices, company sizes and what funds hold.";
}

const MixTable: React.FC<{ title: string; about: string; slices: Slice[]; empty: string; privacy: boolean }> = ({
  title,
  about,
  slices,
  empty,
  privacy,
}) => (
  <section className="min-w-0 space-y-2">
    <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
    <Card>
      {slices.length === 0 ? (
        <p className="px-3 py-2 text-sm text-ink-muted">{empty}</p>
      ) : (
        <table className="cv-ledger-table" aria-label={title}>
          <tbody>
            {slices.map((s) => (
              <tr key={s.label}>
                <td className="w-full space-y-1">
                  <div>{s.label}</div>
                  <ShareBar pct={Number(s.pct)} />
                </td>
                <td className="num">
                  <ShortMoney reach value={s.value} privacy={privacy} />
                </td>
                <td className="num font-semibold">{s.pct}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="px-3 py-2 text-sm text-ink-muted">{about}</p>
    </Card>
  </section>
);

/** The companies behind shares and share funds, by size and by sector. */
export const EquityMix: React.FC<{ data: OverviewResponse; privacy: boolean }> = ({ data, privacy }) => (
  <>
    <MixTable
      title="Company size"
      about="Your own shares and what your share funds hold, by market cap: what a whole company is worth."
      slices={data.market_cap_mix ?? []}
      empty={noSizes(data)}
      privacy={privacy}
    />
    <MixTable
      title="Top sectors"
      about="Your own shares and what your share funds hold, by line of business."
      slices={data.sector_mix ?? []}
      empty={noSizes(data)}
      privacy={privacy}
    />
  </>
);
