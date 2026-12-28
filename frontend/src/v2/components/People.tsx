import React from "react";
import type { components } from "../../api/schema";
import { QualityBadge } from "../../components/common/QualityBadge";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import { TrendLine } from "./drawings";
import { CardsOrTable, Fact, FigureCard } from "./FigureCard";
import type { RangedReport } from "../hooks/useRangedReport";
import { PanelRange, rangeText } from "./PanelRange";
import { UpdatedOn } from "./UpdatedOn";

type Person = components["schemas"]["SummaryPersonDto"];
type Trends = components["schemas"]["PeopleTrendsResponse"];
type Holder = components["schemas"]["BankHolderDto"];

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

const share = (person: { share_pct: string | null }) => (person.share_pct === null ? "—" : `${person.share_pct}%`);

const PersonCard: React.FC<{
  person: Person;
  lines: RangedReport<Trends>;
  privacy: boolean;
  onOpen: () => void;
}> = ({
  person,
  lines,
  privacy,
  onOpen,
}) => (
  <FigureCard
    strong
    label={person.label}
    className="h-full"
    figure={
      <div className="text-lg font-semibold sm:text-xl">
        <Money value={person.net_worth} privacy={privacy} />
      </div>
    }
    drawing={
      lines.data ? (
        <TrendLine
          label={`${person.label}'s net worth, ${rangeText(lines.data.range)}`}
          points={lines.data.trends[person.pan_id] ?? []}
          none="No values in this period"
        />
      ) : (
        <p className="h-9 text-xs text-brand-ink-muted">{lines.failed ? "Line couldn't be loaded" : "Loading…"}</p>
      )
    }
    footer={
      <Button variant="link" size="sm" aria-label={`${person.label}: open Holdings`} onClick={onOpen}>
        Holdings →
      </Button>
    }
  >
    <div className="text-base font-semibold">
      <Money
        value={person.total_gain}
        privacy={privacy}
        signed
        showArrow
        pct={person.total_gain_pct}
        wrapPct
      />
    </div>
    <dl className="flex flex-wrap justify-between gap-x-4 gap-y-1 text-sm">
      <Fact name="XIRR">
        <Xirr person={person} />
      </Fact>
      <Fact name="Share">
        <span className="font-semibold">{share(person)}</span>
      </Fact>
      {Number(person.loans?.owed ?? 0) > 0 && (
        <Fact name="Loans">
          <Money value={person.loans!.owed} privacy={privacy} />
        </Fact>
      )}
    </dl>
    <UpdatedOn of="people" id={person.pan_id} subject={person.label} />
    <QualityBadge quality={person.net_worth_quality} subject={`${person.label}'s net worth`} compact />
  </FigureCard>
);

interface PeopleProps {
  people: Person[];
  /** HUFs and others with only bank accounts here. */
  holders: Holder[];
  noOwner: string | null;
  /** Each person's net worth over the range chosen here. */
  lines: RangedReport<Trends>;
  privacy: boolean;
  onOpen: (panId: string) => void;
}

/** One card per family member, or one row in the table. Choosing one opens their holdings. */
export const People: React.FC<PeopleProps> = (props) => {
  const { people, holders, noOwner, lines, privacy, onOpen } = props;
  return (
    <CardsOrTable
      title="By person"
      table={<PeopleTable {...props} />}
      control={people.length > 0 && <PanelRange of="By person" range={lines} />}
      cardsNote={
        people.length > 0 && lines.data && `Lines: net worth, ${rangeText(lines.data.range)}, each on its own scale.`
      }
      note={`Gain is on what is held now.${people.some((p) => p.loans) ? " Share is of assets, before loans." : ""}`}
    >
      <ul className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        {people.map((p) => (
          <li key={p.pan_id} className="min-w-0">
            <PersonCard person={p} lines={lines} privacy={privacy} onOpen={() => onOpen(p.pan_id)} />
          </li>
        ))}
        {holders.map((h) => (
          <li key={h.label} className="min-w-0">
            <FigureCard
              strong
              label={h.label}
              className="h-full"
              figure={
                <div className="text-lg font-semibold sm:text-xl">
                  <Money value={h.net_worth} privacy={privacy} />
                </div>
              }
            >
              <p className="text-sm text-ink-muted">Bank money only</p>
              <dl className="text-sm">
                <Fact name="Share">
                  <span className="font-semibold">{share(h)}</span>
                </Fact>
              </dl>
            </FigureCard>
          </li>
        ))}
      </ul>
      {noOwner && <NoOwner value={noOwner} privacy={privacy} />}
    </CardsOrTable>
  );
};

const NoOwner: React.FC<{ value: string; privacy: boolean }> = ({ value, privacy }) => (
  <p className="px-3 py-2 text-sm text-warning">
    <Money value={value} privacy={privacy} /> is in accounts without an owner, so it isn&apos;t under anyone.
  </p>
);

const PeopleTable: React.FC<PeopleProps> = ({ people, holders, noOwner, privacy, onOpen }) => (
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
              <UpdatedOn of="people" id={p.pan_id} subject={p.label} />
              <div className="sm:hidden">
                <Xirr person={p} />
              </div>
            </td>
            <td className="num">
              <span className="font-semibold">
                <Money value={p.net_worth} privacy={privacy} />
              </span>{" "}
              <span className="text-xs text-ink-muted sm:max-xl:hidden 2xl:hidden">
                {share(p)}
              </span>
              <div className="text-xs sm:hidden">
                <Gain person={p} privacy={privacy} />
              </div>
              <QualityBadge quality={p.net_worth_quality} subject={`${p.label}'s net worth`} compact />
            </td>
            <td className="num hidden sm:max-xl:table-cell 2xl:table-cell">{share(p)}</td>
            <td className="num hidden sm:table-cell">
              <Gain person={p} privacy={privacy} />
            </td>
            <td className="num hidden sm:table-cell">
              <Xirr person={p} inColumn />
            </td>
          </tr>
        ))}
        {holders.map((h) => (
          <tr key={h.label}>
            <td>
              {h.label}
              <div className="text-xs text-ink-muted">Bank money only</div>
            </td>
            <td className="num">
              <span className="font-semibold">
                <Money value={h.net_worth} privacy={privacy} />
              </span>{" "}
              <span className="text-xs text-ink-muted sm:max-xl:hidden 2xl:hidden">{share(h)}</span>
            </td>
            <td className="num hidden sm:max-xl:table-cell 2xl:table-cell">{share(h)}</td>
            <td className="num hidden sm:table-cell">—</td>
            <td className="num hidden sm:table-cell">—</td>
          </tr>
        ))}
      </tbody>
    </table>
    {noOwner && <NoOwner value={noOwner} privacy={privacy} />}
  </Card>
);
