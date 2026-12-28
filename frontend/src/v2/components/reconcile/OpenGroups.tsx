import React from "react";
import { Rupees } from "../../../components/bank/bankShared";
import { Button, Card } from "../../../components/ui";
import { count, dayRange } from "../bank/bankText";
import { Fold, useFirst } from "./Fold";
import { Items } from "./Items";
import { CAUSES, groupTitle, type Group } from "./reconcileText";

const FEW = 5;

interface ListProps {
  /** The filters chosen, which a group's items keep. */
  query: Record<string, string>;
  refreshToken: number;
  privacy: boolean;
  onChanged: () => void;
}

const Amounts: React.FC<{ group: Group; privacy: boolean }> = ({ group, privacy }) => (
  <>
    {(["money_out", "money_in"] as const).map(
      (side) =>
        group[side] !== null && (
          <span key={side} className="block tabular-nums">
            <span className="text-xs text-ink-muted">{side === "money_out" ? "Out " : "In "}</span>
            <span className="font-semibold">
              <Rupees value={group[side]} privacy={privacy} whole={Number(group[side]) >= 100} />
            </span>
          </span>
        )
    )}
  </>
);

const Cause: React.FC<{ title: string; fix: string; groups: Group[] } & ListProps> = ({
  title, fix, groups, query, ...rest
}) => {
  const { shown, more, showAll } = useFirst(groups, FEW);
  return (
    <Card as="section" className="min-w-0">
      <div className="px-3 pt-3 pb-2 sm:px-4">
        <h3 className="text-base font-semibold tracking-tight">
          {title} <span className="font-normal text-ink-muted">({groups.length})</span>
        </h3>
        <p className="text-sm text-ink-muted">{fix}</p>
      </div>
      <div className="border-t border-rule">
        {shown.map((g) => {
          const name = groupTitle(g, rest.privacy);
          return (
            <Fold
              key={g.id}
              title={name}
              detail={`${g.owner_labels.join(" or ")} · ${count(g.count, "entry", "entries")} · ${dayRange(g.start, g.end)}`}
              end={<Amounts group={g} privacy={rest.privacy} />}
            >
              <Items label={`${name}, ${g.owner_labels.join(" or ")}`} query={{ ...query, group: g.id }} withReasons={g.cause === "amount_differs"} {...rest} />
            </Fold>
          );
        })}
      </div>
      {more && (
        <div className="border-t border-rule px-3 py-1 text-center">
          <Button variant="link" size="sm" aria-label={`${more}: ${title}`} onClick={showAll}>
            {more}
          </Button>
        </div>
      )}
    </Card>
  );
};

/** Open groups by what is wrong, largest first. Side by side, the first cause has a column of its own. */
export const OpenGroups: React.FC<{ groups: Group[] } & ListProps> = ({ groups, ...rest }) => {
  const [first, ...others] = CAUSES.filter(({ cause }) => groups.some((g) => g.cause === cause)).map(
    ({ cause, title, fix }) => (
      <Cause key={cause} title={title} fix={fix} groups={groups.filter((g) => g.cause === cause)} {...rest} />
    )
  );
  return (
    <div className="grid grid-cols-1 items-start gap-3 xl:grid-cols-2">
      {first}
      {others.length > 0 && <div className="min-w-0 space-y-3">{others}</div>}
    </div>
  );
};
