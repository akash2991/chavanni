import React from "react";
import type { components } from "../../api/schema";
import { QualityBadge } from "../../components/common/QualityBadge";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";

type Person = components["schemas"]["SummaryPersonDto"];

const Gain: React.FC<{ person: Person; privacy: boolean }> = ({ person, privacy }) => (
  <Money
    value={person.total_gain}
    privacy={privacy}
    signed
    showArrow
    pct={person.total_gain_pct}
    wrapPct
    className="justify-end"
  />
);
const Xirr: React.FC<{ person: Person; inColumn?: boolean }> = ({ person, inColumn }) => (
  <ReturnBadge
    kind="XIRR"
    ratePct={person.xirr_pct}
    annualised={person.xirr_annualised}
    compact
    inColumn={inColumn}
  />
);

/** One row per family member. Choosing one opens their holdings. */
export const People: React.FC<{
  people: Person[];
  noOwner: string | null;
  privacy: boolean;
  onOpen: (panId: string) => void;
}> = ({ people, noOwner, privacy, onOpen }) => (
  <section className="min-w-0 space-y-2">
    <h2 className="text-lg font-semibold tracking-tight">By person</h2>
    <Card className="overflow-x-auto">
      <table className="cv-ledger-table" aria-label="By person">
        <thead>
          <tr>
            <th>Person</th>
            <th className="num">Net worth</th>
            <th className="num hidden sm:max-xl:table-cell 2xl:table-cell">Share</th>
            <th className="num hidden sm:table-cell">Gain, not sold yet</th>
            <th className="num hidden sm:table-cell">XIRR</th>
          </tr>
        </thead>
        <tbody>
          {people.map((p) => (
            <tr key={p.pan_id}>
              <td>
                <Button
                  variant="link"
                  size="sm"
                  aria-label={`${p.label}: open Holdings`}
                  onClick={() => onOpen(p.pan_id)}
                >
                  {p.label}
                </Button>
                <div className="sm:hidden">
                  <Xirr person={p} />
                </div>
              </td>
              <td className="num">
                <span className="font-semibold">
                  <Money value={p.net_worth} privacy={privacy} />
                </span>{" "}
                <span className="text-xs text-ink-muted sm:max-xl:hidden 2xl:hidden">
                  {p.share_pct === null ? "—" : `${p.share_pct}%`}
                </span>
                <div className="text-xs sm:hidden">
                  <Gain person={p} privacy={privacy} />
                </div>
                <QualityBadge quality={p.net_worth_quality} subject={`${p.label}'s net worth`} compact />
              </td>
              <td className="num hidden sm:max-xl:table-cell 2xl:table-cell">{p.share_pct === null ? "—" : `${p.share_pct}%`}</td>
              <td className="num hidden sm:table-cell">
                <Gain person={p} privacy={privacy} />
              </td>
              <td className="num hidden sm:table-cell">
                <Xirr person={p} inColumn />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {noOwner && (
        <p className="px-3 py-2 text-sm text-warning">
          <Money value={noOwner} privacy={privacy} /> is in accounts without an owner, so it is in no row.
        </p>
      )}
    </Card>
  </section>
);
