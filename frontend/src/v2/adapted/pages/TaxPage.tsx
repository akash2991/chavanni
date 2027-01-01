import React, { useEffect, useState } from "react";
import type { components } from "../../../api/schema";
import { InfoTip } from "../../../components/common/InfoTip";
import { PanText } from "../../../components/common/PanText";
import { QualityBadge } from "../../../components/common/QualityBadge";
import { Money, formatIndianNumber } from "../../../components/money/Money";
import { AnnouncedDividends } from "../../../components/tax/AnnouncedDividends";
import { ForeignAssetsTab } from "../../../components/tax/ForeignAssetsTab";
import { ForeignTaxPanel } from "../../../components/tax/ForeignTax";
import { SaleExpandContext } from "../../../components/tax/RuleDetails";
import { TaxHarvestTab } from "../../../components/tax/TaxHarvestTab";
import { TaxIncomeView } from "../../../components/tax/TaxIncomeView";
import { TaxPanPicker } from "../../../components/tax/TaxPanPicker";
import { TaxRealizedTab } from "../../../components/tax/TaxRealizedTab";
import { Badge, buttonClass, Callout, Card, Select, Tabs } from "../../../components/ui";
import { STAYS_IN_REACH, usePartStart } from "../../lib/partStart";
import { useSection } from "../../lib/section";
import type { EventEditPayload } from "../../../lib/eventEdit";
import { maskPanText, panById } from "../../../lib/pan";
import { isHufPan } from "../../lib/pan";
import { qualityBrief } from "../../../lib/quality";
import { GroupReturns, TaxReturns, useTaxReturns } from "../../components/TaxReturns";
import { plainTaxNote } from "../../../lib/tax";
import { FilesLink } from "../../components/FilesLink";
import { PlanBlock } from "../../components/planning/PlanBlock";

const TAX_PARTS = ["realized", "harvest", "income", "foreign", "returns"] as const;

type PanDto = components["schemas"]["PanDto"];
type GainsResponse = components["schemas"]["GainsResponse"];
type TaxHarvestResponse = components["schemas"]["TaxHarvestResponse"];
type IncomeResponse = components["schemas"]["IncomeResponse"];
type TaxLabelsResponse = components["schemas"]["TaxLabelsResponse"];

/** Tax returns can be listed for every year at once; the other tabs are always for one. */
const ALL_YEARS = "all";

const ExemptionOrderStatus: React.FC<{
  gains: GainsResponse;
  place: "exemption" | "estimated-tax";
  label: string;
}> = ({ gains, place, label }) => {
  if (!gains.exemption_order_note) return null;
  return (
    <div
      data-testid={`exemption-order-${place}`}
      className="text-xs text-warning flex flex-wrap items-center gap-1.5"
    >
      <span>{label}</span>
      <Badge tone="warning">Not verified</Badge>
      <InfoTip
        label="Exemption-order reading"
        explanation={gains.exemption_order_note}
      />
    </div>
  );
};

export interface TaxPageProps {
  pans: PanDto[];
  /** Opaque `pan_id` of the PAN in scope ("" for the family). */
  selectedPan: string;
  onSelectPan: (panId: string) => void;
  availableFys: string[];
  selectedFy: string;
  onSelectFy: (fy: string) => void;
  gains: GainsResponse | null;
  harvest: TaxHarvestResponse | null;
  income: IncomeResponse | null;
  taxLabels: TaxLabelsResponse | null;
  privacy: boolean;
  themeKey: string;
  /** Saves a cost and purchase date for the event that opened a lot (PATCH /api/events/{id}). */
  onEditEvent: (eventId: number, payload: EventEditPayload) => Promise<void>;
  /** Saves whether a person was resident and ordinarily resident in a year; null clears it. */
  onSaveResidency: (panId: string, fy: string, answer: boolean | null) => Promise<void>;
  /** Loads the page's figures again after missing prices are fetched or dividends are added. */
  onPricesSaved: () => Promise<void>;
  /** Opens the holding panel (with the tax-class chooser) for a fund on a sale row. */
  onOpenTaxClass: (instrumentId: number) => void;
  sampleMode?: boolean;
  /** Opened from a link to the tax returns. */
  returnsFirst?: boolean;
  /** Shows an error in the app's normal banner; falls back to an inline alert. */
}

export const TaxPage: React.FC<TaxPageProps> = ({
  pans,
  selectedPan,
  onSelectPan,
  availableFys,
  selectedFy,
  onSelectFy,
  gains,
  harvest,
  income,
  taxLabels: loadedTaxLabels,
  privacy,
  themeKey,
  onEditEvent,
  onSaveResidency,
  onPricesSaved,
  onOpenTaxClass,
  sampleMode = false,
  returnsFirst = false,
}) => {
  // Labels still loading for a newly picked year must not show the previous year's rates.
  const taxLabels = loadedTaxLabels?.fy === selectedFy ? loadedTaxLabels : null;
  const [savedTab, setTab] = useSection("tax", TAX_PARTS);
  const { bar, chosen } = usePartStart<HTMLDivElement>(savedTab);
  // A link to the returns opens them once; after that the tab chosen here counts.
  const [toReturns, setToReturns] = useState(returnsFirst);
  const chosenTab = toReturns ? "returns" : savedTab;
  const hasForeign = !!selectedPan && !!gains?.foreign_worksheets;
  // The choice is kept while another person or year without foreign shares is on screen.
  const tab = chosenTab === "foreign" && !hasForeign ? "realized" : chosenTab;
  const returns = useTaxReturns(selectedPan, tab === "returns");
  const [returnsFy, setReturnsFy] = useState(ALL_YEARS);
  const fyChoices = tab === "returns" ? [...new Set([...availableFys, ...returns.years])].sort().reverse() : availableFys;
  // The choice is kept while a person without papers for that year is on screen.
  const returnsYear = fyChoices.includes(returnsFy) ? returnsFy : ALL_YEARS;
  const chooseFy = (fy: string) => {
    setReturnsFy(fy);
    if (availableFys.includes(fy)) onSelectFy(fy);
  };
  const showsGains = tab === "realized" || tab === "harvest";
  const [costEntryKey, setCostEntryKey] = useState<string | null>(null);
  const [costEntryBusy, setCostEntryBusy] = useState(false);
  const [expandedSaleKey, setExpandedSaleKey] = useState<string | null>(null);
  const [expandedIncomeKey, setExpandedIncomeKey] = useState<number | null>(null);
  const [expandedSpecKey, setExpandedSpecKey] = useState<string | null>(null);
  // With exactly one person, a person is required here and there is nothing to choose.
  // The Family scope option and picker stay wherever multiple people exist.
  useEffect(() => {
    if (!selectedPan && pans.length === 1) {
      onSelectPan(pans[0].pan_id);
    }
  }, [pans, selectedPan, onSelectPan]);
  const scopedPan = panById(pans, selectedPan);
  const scopeName = scopedPan ? maskPanText(scopedPan.label) : "this PAN";
  const unknownFigures = new Set(gains?.unknown_figures ?? []);
  const figureUnknown = (key: string) => unknownFigures.has(key);
  const foreignInSlab = Boolean(gains?.slab_includes_foreign);
  const limitNum = Number(gains?.ltcg_112a_exemption_limit || 0);
  const usedNum = Number(gains?.ltcg_112a_exemption_used || 0);
  const pctUsed = limitNum > 0 ? Math.min(100, (usedNum / limitNum) * 100) : 0;
  // Headroom is the exemption plus losses that new 112A gains would set off first, so it can
  // exceed the exemption itself (e.g. ₹1.75 L after a ₹50,000 net 112A loss).
  const limitLabel = `₹${formatIndianNumber(limitNum, { compact: true })}`;
  const gainsHeadroomNum = Number(gains?.ltcg_112a_headroom || 0);
  // The asset filter only limits which rows are listed. Totals, tax and headroom are PAN-wide,
  // because the 112A exemption and loss set-off apply across all of a PAN's assets.
  const rowsFiltered =
    tab === "harvest"
      ? !!harvest && harvest.rows_filter !== "all"
      : !!gains && gains.rows_filter !== "all";
  const barTone =
    pctUsed >= 100
      ? "bg-loss"
      : pctUsed >= 80
      ? "bg-warning"
      : "bg-indicator";

  return (
    <SaleExpandContext.Provider
      value={{
        expandedKey: expandedSaleKey,
        toggle: (key) =>
          setExpandedSaleKey((prev) => (prev === key ? null : key)),
      }}
    >
    <div className="space-y-4">
      {/* Unified Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-xl font-semibold tracking-tight">
            {tab === "income"
              ? "Dividends & Interest Income"
              : tab === "foreign"
              ? "Foreign Assets & Tax"
              : tab === "returns"
              ? "Tax returns"
              : "Tax & Schedule 112A"}
          </h1>
          <span className="inline-flex items-center gap-1.5 text-sm px-2 py-0.5 rounded-box border border-rule bg-surface-raised">
            {scopedPan ? (
              <>
                <span className="font-semibold">{maskPanText(scopedPan.label)}</span>
                <span className="text-ink-muted">PAN</span>
                <PanText pan={scopedPan.pan} privacy={privacy} />
              </>
            ) : (
              <span className="font-mono-figure">Family Scope</span>
            )}
          </span>
          <div className="w-52">
            <Select
              label="Financial Year"
              value={tab === "returns" ? returnsYear : selectedFy}
              onValueChange={chooseFy}
              options={[
                ...(tab === "returns" ? [{ value: ALL_YEARS, label: "All years" }] : []),
                ...fyChoices.map((fy) => ({ value: fy, label: `FY ${fy}` })),
              ]}
            />
          </div>
          {tab === "returns" && <GroupReturns returns={returns} year={returnsYear === ALL_YEARS ? "" : returnsYear} />}
        </div>

      </div>

      <PlanBlock place="tax" privacy={privacy} />

      {taxLabels && taxLabels.status === "not_verified" && (
        <div role="status">
          <Callout
            tone="warning"
            title={`Tax rate labels for FY ${selectedFy || "unknown"} are not verified.`}
          >
            {plainTaxNote(taxLabels.stcg_111a_note)}
          </Callout>
        </div>
      )}

      <div ref={bar} data-testid="section-strip" className={`${STAYS_IN_REACH} -mx-1 px-1 pt-1`}>
      <Tabs
        label="Tax views"
        value={tab}
        onValueChange={(next) => {
          chosen();
          setToReturns(false);
          setTab(next);
        }}
        items={[
          {
            value: "realized",
            label: selectedPan ? `Realized gains (${gains?.rows.length || 0})` : "Realized gains & 112A",
          },
          { value: "harvest", label: "Tax harvesting" },
          { value: "income", label: `Dividends & Interest (${income?.events.length || 0})` },
          ...(hasForeign ? [{ value: "foreign" as const, label: "Foreign assets" }] : []),
          { value: "returns", label: "Tax returns" },
        ]}
      />
      </div>

      {selectedPan && (tab === "realized" || tab === "income") && gains?.foreign_tax && (
        <ForeignTaxPanel
          key={`${selectedPan}-${gains.fy}`}
          status={gains.foreign_tax}
          otherMethod={tab === "realized" ? gains.other_method ?? null : null}
          fy={gains.fy}
          name={scopeName}
          privacy={privacy}
          onAnswer={(answer) => onSaveResidency(selectedPan, gains.fy, answer)}
        />
      )}

      {scopedPan && isHufPan(scopedPan.pan) && (
        <Callout tone="warning" title="HUF tax isn't supported">
          Chavanni&apos;s tax rules are written for individuals. Exemptions, rebates and rates here can be
          wrong for a HUF, so don&apos;t file from these figures without checking them.
        </Callout>
      )}

      {selectedPan && showsGains && gains && gains.tax_quality.state !== "exact" && (
        <div role="status">
          <Callout tone="warning">
            {qualityBrief(gains.tax_quality, privacy).map((line) => (
              <p key={line}>{line}</p>
            ))}
          </Callout>
        </div>
      )}

      {/* Exemption Summary Strip (when single PAN & gains/harvest tabs) */}
      {selectedPan && showsGains && gains && (
        <div className="cv-stats grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 items-stretch">
          <Card className="p-4 space-y-1.5 min-w-0">
            <div className="text-xs label-case tracking-wider font-semibold text-ink-muted flex items-center gap-1 flex-wrap min-w-0">
              <span>{taxLabels?.ltcg_112a_label ?? "Equity LTCG"}</span>
              <InfoTip term="SEC_112A" explanation={taxLabels?.ltcg_112a_note} />
            </div>
            <div className="text-xl font-semibold flex flex-wrap items-center gap-1.5">
              <Money
                value={figureUnknown("ltcg_112a_gain") ? null : gains.ltcg_112a_gain}
                privacy={privacy}
                signed
                showArrow
              />
              <QualityBadge
                quality={gains.tax_quality}
                subject="Equity LTCG (112A)"
                compact
              />
            </div>
            <div className="h-2 rounded-full bg-surface-track overflow-hidden">
              <div
                className={`h-full w-full origin-left motion-slide ${barTone}`}
                style={{ scale: `${figureUnknown("ltcg_112a_gain") || figureUnknown("ltcg_112a_exemption_used") ? 0 : pctUsed / 100} 1` }}
              />
            </div>
            {figureUnknown("ltcg_112a_headroom") ? (
              <div className="text-xs text-ink-muted flex flex-wrap items-center gap-1">
                <span>
                  Tax-free room left: <Money value={null} privacy={privacy} />
                </span>
                <span className="ml-2">
                  Exemption left:{" "}
                  <Money
                    value={
                      figureUnknown("ltcg_112a_exemption_left")
                        ? null
                        : gains.ltcg_112a_exemption_left
                    }
                    privacy={privacy}
                  />
                </span>
                <QualityBadge
                  quality={gains.tax_quality}
                  subject="Tax-free 112A room"
                  compact
                />
              </div>
            ) : (
              <>
                <div className="text-xs text-ink-muted flex flex-wrap items-center gap-1">
                  <span>
                    Tax-free room left:{" "}
                    <Money value={gains.ltcg_112a_headroom} privacy={privacy} />
                  </span>
                  <QualityBadge
                    quality={gains.tax_quality}
                    subject="Tax-free 112A room"
                    compact
                  />
                </div>
                <div className="text-xs text-ink-muted">
                  {gainsHeadroomNum > limitNum
                    ? `${limitLabel} exemption plus losses that new gains offset first`
                    : gainsHeadroomNum <= 0
                    ? "New 112A gains would add to the estimated tax"
                    : `Yearly exemption: ${limitLabel}`}
                </div>
                <div className="text-xs text-ink-muted">
                  Exemption left:{" "}
                  <Money
                    value={
                      gains.ltcg_112a_exemption_left ??
                      Number(gains.ltcg_112a_exemption_limit) -
                        Number(gains.ltcg_112a_exemption_used)
                    }
                    privacy={privacy}
                  />
                </div>
              </>
            )}
            <ExemptionOrderStatus
              gains={gains}
              place="exemption"
              label="Exemption set against 10% gains first"
            />
          </Card>

          <Card className="p-4 space-y-1 min-w-0">
            <div className="text-xs label-case tracking-wider font-semibold text-ink-muted flex items-center gap-1 flex-wrap min-w-0">
              <span>{taxLabels?.stcg_111a_label ?? "Equity STCG"}</span>
              <InfoTip term="SEC_111A" explanation={taxLabels?.stcg_111a_note} />
            </div>
            <div className="text-xl font-semibold flex flex-wrap items-center gap-1.5">
              <Money
                value={figureUnknown("stcg_111a_gain") ? null : gains.stcg_111a_gain}
                privacy={privacy}
                signed
                showArrow
              />
              <QualityBadge
                quality={gains.gains_quality}
                subject="Equity STCG (111A)"
                compact
              />
            </div>
            <div className="text-xs text-ink-muted">
              Est. tax:{" "}
              <Money
                value={figureUnknown("estimated_stcg_111a_tax") ? null : gains.estimated_stcg_111a_tax}
                privacy={privacy}
              />
            </div>
          </Card>

          <Card className="p-4 space-y-1 min-w-0">
            <div className="text-xs label-case tracking-wider font-semibold text-ink-muted flex items-center gap-1 flex-wrap min-w-0">
              <span>
                {taxLabels?.debt_50aa_label ?? "Debt / specified funds (Slab)"}
                {foreignInSlab && " and short-term foreign shares"}
              </span>
              <InfoTip
                term="SEC_50AA"
                explanation={
                  taxLabels && foreignInSlab
                    ? `${taxLabels.debt_50aa_note} Foreign shares held for 24 months or less are also taxed at your slab rate.`
                    : taxLabels?.debt_50aa_note
                }
              />
            </div>
            <div className="text-xl font-semibold flex flex-wrap items-center gap-1.5">
              <Money
                value={figureUnknown("stcg_slab_gain") ? null : gains.stcg_slab_gain}
                privacy={privacy}
                signed
                showArrow
              />
              <QualityBadge
                quality={gains.gains_quality}
                subject={foreignInSlab ? "Gains taxed at slab rates" : "Debt / 50AA gains"}
                compact
              />
            </div>
            <div className="text-xs text-ink-muted">
              {taxLabels?.ltcg_112_label ?? "Other LTCG"}:{" "}
              <Money value={figureUnknown("ltcg_112_gain") ? null : gains.ltcg_112_gain} privacy={privacy} />
            </div>
          </Card>

          <Card data-testid="estimated-tax-card" className="p-4 space-y-1 min-w-0 flex flex-col">
            <div className="text-xs label-case tracking-wider font-semibold text-ink-muted flex items-center gap-1 flex-wrap">
              <span>Est. CG Tax (all capital gains)</span>
              {(gains.estimate_leaves_out ?? []).length > 0 && (
                <InfoTip
                  label={`What this estimate leaves out (${(gains.estimate_leaves_out ?? []).length})`}
                  explanation={(gains.estimate_leaves_out ?? []).map((item) => `• ${item}`).join("\n")}
                />
              )}
            </div>
            <div className="text-xl font-semibold flex flex-wrap items-center gap-1.5">
              <Money
                value={
                  figureUnknown("estimated_total_tax")
                    ? null
                    : Number(
                        gains.estimated_total_tax ??
                          Number(gains.estimated_ltcg_112a_tax) +
                            Number(gains.estimated_stcg_111a_tax) +
                            Number(gains.estimated_ltcg_112_tax)
                      )
                }
                privacy={privacy}
              />
              <QualityBadge
                quality={gains.tax_quality}
                subject="Estimated capital gains tax"
                compact
              />
            </div>
            <div className="text-xs text-ink-muted">
              Taxable 112A:{" "}
              <Money value={figureUnknown("ltcg_112a_taxable") ? null : gains.ltcg_112a_taxable} privacy={privacy} />
            </div>
            <ExemptionOrderStatus
              gains={gains}
              place="estimated-tax"
              label="Estimated tax uses the exemption on 10% gains first"
            />
            <div className="text-xs text-ink-muted flex flex-wrap items-center gap-1.5">
              <span>Losses set off lowest-taxed first</span>
              <Badge tone="warning">Not verified</Badge>
              <InfoTip label="Loss set-off order" explanation={gains.loss_set_off_note} />
            </div>
          </Card>
        </div>
      )}

      {selectedPan && showsGains && rowsFiltered && (
        <p className="text-sm text-ink-muted">
          Filters only change the rows below; totals cover all this PAN&apos;s assets.
        </p>
      )}

      {tab === "income" && (
        <TaxIncomeView
          income={income}
          privacy={privacy}
          themeKey={themeKey}
          expandedIncomeKey={expandedIncomeKey}
          setExpandedIncomeKey={setExpandedIncomeKey}
          announced={
            // A new person or data set starts afresh, so nothing typed is saved for the wrong one.
            <AnnouncedDividends
              key={`announced-${selectedPan}-${sampleMode}`}
              pans={pans}
              panId={selectedPan}
              privacy={privacy}
              refreshKey={income}
              onSaved={onPricesSaved}
            />
          }
        />
      )}

      {showsGains && !selectedPan && pans.length === 0 && (
        <Card className="p-6 max-w-2xl space-y-3">
          <h2 className="font-serif-display text-2xl leading-tight text-ink">
            No family members yet
          </h2>
          <p className="text-base text-ink-muted leading-relaxed">
            This page shows realized gains, tax harvesting options and the Schedule 112A export for
            one person at a time. Import a statement to add your first PAN, or add a PAN in
            Settings → Family &amp; PANs; then the gains, tax estimate and disposals for the
            financial year will appear here.
          </p>
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <FilesLink />
            <a href="#settings?tab=family" className={buttonClass("secondary", "md")}>
              Add a PAN in Settings
            </a>
          </div>
        </Card>
      )}

      {showsGains && !selectedPan && pans.length > 0 && (
        <TaxPanPicker
          pans={pans}
          selectedFy={selectedFy}
          taxLabels={taxLabels}
          onSelectPan={onSelectPan}
        />
      )}

      {tab === "realized" && selectedPan && gains && (
        <TaxRealizedTab
          gains={gains}
          privacy={privacy}
          selectedFy={selectedFy}
          scopeName={scopeName}
          expandedSaleKey={expandedSaleKey}
          rowsFiltered={rowsFiltered}
          expandedSpecKey={expandedSpecKey}
          setExpandedSpecKey={setExpandedSpecKey}
          costEntryKey={costEntryKey}
          setCostEntryKey={setCostEntryKey}
          costEntryBusy={costEntryBusy}
          setCostEntryBusy={setCostEntryBusy}
          onEditEvent={onEditEvent}
          onOpenTaxClass={onOpenTaxClass}
        />
      )}

      {tab === "harvest" && selectedPan && harvest && (
        <TaxHarvestTab
          harvest={harvest}
          privacy={privacy}
          selectedFy={selectedFy}
        />
      )}

      {tab === "returns" && <TaxReturns returns={returns} panId={selectedPan} year={returnsYear === ALL_YEARS ? "" : returnsYear} privacy={privacy} />}

      {tab === "foreign" && gains && (
        <ForeignAssetsTab
          key={`${selectedPan}-${gains.fy}`}
          panId={selectedPan}
          name={scopeName}
          gains={gains}
          privacy={privacy}
          onAnswer={(answer) => onSaveResidency(selectedPan, gains.fy, answer)}
          onOpenHolding={onOpenTaxClass}
          onPricesSaved={onPricesSaved}
        />
      )}

      <footer className="text-sm text-ink-muted pt-3 border-t border-rule">
        {taxLabels?.rules_disclaimer ||
          gains?.rules_disclaimer ||
          income?.rules_disclaimer ||
          harvest?.rules_disclaimer ||
          "Estimate, not tax advice."}
      </footer>
    </div>
    </SaleExpandContext.Provider>
  );
};
