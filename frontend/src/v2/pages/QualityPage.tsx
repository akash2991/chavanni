import React, { useCallback, useState } from "react";
import type { components } from "../../api/schema";
import { EmptyState } from "../../components/common/EmptyState";
import { InfoTip } from "../../components/common/InfoTip";
import { Button, Card } from "../../components/ui";
import { ChevronDown, ChevronRight } from "../../components/ui/icons";
import { formatDayMonth } from "../../lib/istDate";
import { DataChecks, type DataChecksProps } from "../adapted/pages/DataHealthPage";
import { DecisionNotice } from "../components/bank/DecisionNotice";
import { useDecisions } from "../components/bank/useDecisions";
import { Legend, LevelBars, type Choice, type Confidence } from "../components/confidence/LevelBars";
import { Worklist } from "../components/confidence/Worklist";
import { FilesLink } from "../components/FilesLink";
import { LoadError } from "../components/LoadError";
import { OriginalScreenLink } from "../components/OriginalScreenLink";
import { PanelRange, rangeText } from "../components/PanelRange";
import { ViewTop, type FactProps } from "../components/stockMoney/StockView";
import { useRangedReport } from "../hooks/useRangedReport";

type Report = components["schemas"]["ConfidenceResponse"];
type Tally = Confidence["held"];

const ABOUT = [
  "Sure is 5 Proven and 4 Documented. A guess is 2 Estimated and 1 Unknown.",
  "An item is only as sure as its least sure part: its amount, or what it was for.",
  "Money that moved counts each bank payment once. Net worth is what you hold and owe today, so the dates don't change it, and the two are never added.",
  "Something whose amount isn't known is in the list, but not in the percentages.",
];

const NONE: string[] = [];

const share = (pct: string | null) => (pct === null ? "—" : `${pct} %`);

const fact = (name: string, t: Tally): FactProps => ({
  name,
  value: `${share(t.sure_pct)} sure`,
  note: t.unsure_pct === null ? undefined : `${share(t.unsure_pct)} a guess or unknown`,
});

/** How the share that is sure has moved since the first day it was kept. */
function progress(days: Report["days"]): FactProps[] {
  const [first, last] = [days[0], days.at(-1)];
  if (!first || !last || first.day === last.day || first.held_sure_pct === null || last.held_sure_pct === null) return [];
  const points = parseFloat(last.held_sure_pct) - parseFloat(first.held_sure_pct);
  return [{
    name: `Net worth since ${formatDayMonth(first.day)}`,
    value: points === 0 ? "No change" : `${points > 0 ? "+" : "−"}${Math.abs(points).toFixed(1)} points`,
  }];
}

/** How sure every figure is, and what to settle first. The other checks of the data are under it. */
export const QualityPage: React.FC<DataChecksProps & { owner: string }> = ({ owner, ...checks }) => {
  const { data: health, privacy, onNavigate, onChanged } = checks;
  const [chosen, setChosen] = useState<Choice | null>(null);
  const [showChecks, setShowChecks] = useState(false);
  const [answers, setAnswers] = useState(0);
  const decisions = useDecisions(useCallback(() => {
    setAnswers((n) => n + 1);
    void onChanged?.();
  }, [onChanged]));
  const who = owner ? `owner=${encodeURIComponent(owner)}` : "";
  const report = useRangedReport<Report>("confidence", `/api/confidence${who && `?${who}`}`, answers, "ALL");
  const { data, failed, retry } = report;
  const levels = data?.levels;
  const rated = data?.rated_checks ?? NONE;
  const others = data ? (health.items ?? []).filter((i) => !rated.includes(i.code)).length : 0;
  // Another person or range may have nothing at the level that was chosen.
  const area = levels?.areas.find((a) => a.area === chosen?.area);
  const level = area?.tally.levels.find((l) => l.level === chosen?.level && l.count > 0);
  const query = [who, `period=${report.period}`, area && level ? `area=${area.area}&level=${level.level}` : "below=3"]
    .filter(Boolean).join("&");
  return (
    <div className="space-y-5">
      <OriginalScreenLink />
      <h1 className="text-2xl font-semibold tracking-tight">Quality</h1>
      {failed && <LoadError title="How sure the figures are couldn't be loaded" message={failed} onRetry={retry} />}
      {!levels && !failed && <Card className="h-80 animate-pulse" aria-busy="true" />}
      {levels && levels.areas.length === 0 && (
        <EmptyState title="Nothing to check yet" action={<FilesLink />}>
          Import a statement or add a holding. This page then shows how sure each figure is, and what to settle first.
        </EmptyState>
      )}
      {data && levels && levels.areas.length > 0 && (
        <Card>
          <div className="space-y-4 p-4 sm:p-5" aria-busy={report.loading}>
            <ViewTop
              {...fact("Net worth", levels.held)}
              mark={<InfoTip label="How sure" ariaLabel="About how sure the figures are" explanation={ABOUT.join("\n")} />}
              facts={[fact("Money that moved", levels.moved), ...progress(data.days)]}
            />
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <Legend levels={levels.held.levels} />
              <PanelRange of="money that moved" range={report} className="sm:ml-auto" />
            </div>
            <LevelBars areas={levels.areas} chosen={level ? chosen : null} onChoose={setChosen} privacy={privacy} />
            <p className="text-sm text-ink-muted">{rangeText(data.range)}</p>
          </div>
        </Card>
      )}
      {levels && levels.areas.length > 0 && (
        <Worklist
          query={query}
          title={area && level ? `${area.name}: ${level.level} ${level.name}` : "Settle these first"}
          token={answers}
          privacy={privacy}
          decisions={decisions}
          onOpenPath={onNavigate}
        />
      )}
      <section aria-label="Other checks" className="space-y-3">
        <Button
          variant="link"
          size="sm"
          aria-expanded={showChecks}
          icon={showChecks ? <ChevronDown /> : <ChevronRight />}
          onClick={() => setShowChecks(!showChecks)}
        >
          Other checks: files, feeds, tax details{others > 0 && ` (${others})`}
        </Button>
        {showChecks && <DataChecks {...checks} data={health} rated={rated} />}
      </section>
      <DecisionNotice decisions={decisions} />
    </div>
  );
};
