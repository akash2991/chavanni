import React, { Suspense, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { components } from "../../api/schema";
import { LoadError } from "./LoadError";
import { Button, Card, SegmentedControl } from "../../components/ui";
import type { ScopedReport } from "../hooks/useLoaded";
import { chartSwatches } from "../../lib/overview";
import type { OverviewNavigate } from "../lib/navigate";
import { BANK_ACCOUNTS } from "../lib/assetTypes";
import { ShareRing } from "./drawings";
import { ShortMoney } from "./money/ShortMoney";
import { TypeGain, TypeValue } from "./TypeAmounts";
import { TypeBars } from "./TypeBars";
import { UpdatedOn } from "./UpdatedOn";

type OverviewResponse = components["schemas"]["OverviewResponse"];

/** What the types add up to: net worth before loans. */
const assetsOf = (data: OverviewResponse) => (data.loans ? (data.total_assets ?? null) : data.net_worth);

const swatch = (i: number) => chartSwatches[i % chartSwatches.length];

const TypeDetail = React.lazy(() => import("./TypeDetail"));

/** The two ways to add up the same money: how it is held, and what it is. */
const SECTIONS = {
  investment: {
    title: "By investment type",
    column: "Type",
    all: "All investment types",
    each: "investment type",
    rows: "investment_rows",
    details: "investment_types",
    age: "investment_types",
  },
  asset: {
    title: "By asset type",
    column: "Asset",
    all: "All assets",
    each: "asset",
    rows: "asset_rows",
    details: "assets",
    age: "assets",
  },
} as const;
type By = keyof typeof SECTIONS;

const CHOICES: { value: By; label: string }[] = [
  { value: "investment", label: "Investment type" },
  { value: "asset", label: "Asset type" },
];
const BY_KEY = "chavanni_summary_group_by";

function savedBy(): By {
  try {
    return localStorage.getItem(BY_KEY) === "asset" ? "asset" : "investment";
  } catch {
    return "investment";
  }
}

const Dot: React.FC<{ at: number }> = ({ at }) => (
  <span aria-hidden className={`size-2 shrink-0 rounded-full ${swatch(at)}`} />
);

interface AssetTypesProps {
  data: OverviewResponse;
  breakdown: ScopedReport<components["schemas"]["SummaryV2Response"]>;
  privacy: boolean;
  onNavigate: OverviewNavigate;
  onSelectBucket: (bucket: string) => void;
  /** On an asset type's page: only the ways it has more than one part. */
  within?: string;
}

/** Where the money is, by investment type or by asset type: a ring of shares and a bar for each. One opens to what it is made of. */
export const AssetTypes: React.FC<AssetTypesProps> = ({
  data,
  breakdown,
  privacy,
  onNavigate,
  onSelectBucket,
  within,
}) => {
  const [saved, setBy] = useState(savedBy);
  const choices = within ? CHOICES.filter((c) => data[SECTIONS[c.value].rows].length > 1) : CHOICES;
  const by = choices.some((c) => c.value === saved) || choices.length === 0 ? saved : choices[0].value;
  const [opened, setOpened] = useState<string | null>(null);
  const [pointed, setPointed] = useState<string | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const section = SECTIONS[by];
  const rows = data[section.rows];
  const at = rows.findIndex((row) => row.label === opened);
  const row = at < 0 ? null : rows[at];
  const total = assetsOf(data);
  const shown = rows.find((r) => r.label === pointed) ?? row;

  const choose = (next: By) => {
    setBy(next);
    setOpened(null);
    setPointed(null);
    try {
      localStorage.setItem(BY_KEY, next);
    } catch {
      // Without storage the choice still works; it only isn't remembered.
    }
  };

  // The bar that was pressed is gone, so the keyboard goes on from the heading.
  const open = (label: string) => {
    flushSync(() => {
      setPointed(null);
      setOpened(label);
    });
    title.current?.focus({ preventScroll: true });
  };
  const close = () => {
    const label = opened;
    flushSync(() => setOpened(null));
    const names = [...(list.current?.querySelectorAll<HTMLElement>("[data-type]") ?? [])];
    names.find((el) => el.dataset.type === label)?.querySelector("button")?.focus({ preventScroll: true });
  };
  const made = row && breakdown.data?.[section.details][row.label];
  // Bank money isn't in Holdings, whichever side it is seen from.
  const isBank =
    row?.label === BANK_ACCOUNTS || Boolean(made?.parts.length && made.parts.every((p) => p.label === BANK_ACCOUNTS));
  // From a type's own page there is nowhere else to go, unless the part has a page too.
  const canOpen = isBank || (made && (!within || (made.filter && made.filter !== within)));
  const openHoldings = (panId?: string) => {
    if (isBank) {
      onNavigate("bank", panId ? { panId } : undefined);
      return;
    }
    onSelectBucket(made?.filter ?? "all");
    onNavigate("holdings", panId ? { panId } : undefined);
  };

  const working = (
    <p role="status" className="text-sm text-ink-muted">
      Working out what it is made of…
    </p>
  );
  const detail = row && (
    <div className="min-w-0 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 ref={title} tabIndex={-1} className="flex items-center gap-2 text-md font-semibold">
          <Dot at={at} />
          {row.label}
        </h3>
        <span className="flex flex-wrap gap-2">
          {canOpen && (
            <Button variant="link" size="sm" onClick={() => openHoldings()}>
              {isBank ? "Open Bank →" : made?.filter ? "Open in Holdings →" : "Open all holdings →"}
            </Button>
          )}
          <Button size="sm" onClick={close}>
            ← {section.all}
          </Button>
        </span>
      </div>
      <UpdatedOn of={section.age} id={row.label} subject={row.label} />
      {breakdown.failed ? (
        <LoadError title="This couldn't be loaded" message={breakdown.failed} onRetry={breakdown.retry} />
      ) : made ? (
        <Suspense fallback={working}>
          <TypeDetail
            key={row.label}
            row={row}
            made={made}
            colour={swatch(at)}
            privacy={privacy}
            onNavigate={onNavigate}
            onOpenType={openHoldings}
          />
        </Suspense>
      ) : (
        working
      )}
    </div>
  );
  const ring = (
    <ShareRing
      className={detail ? undefined : "max-w-72 lg:max-w-96"}
      label={`Ring chart of each ${section.each}'s share. The figures are beside it.`}
      active={shown?.label ?? null}
      onPoint={setPointed}
      onPick={(label) => (label === opened ? setOpened(null) : setOpened(label))}
      parts={rows.map((row) => ({ label: row.label, pct: Math.max(0, Number(row.pct ?? 0)) }))}
    >
      <span className={`max-w-32 text-ink-muted ${detail ? "text-xs" : "text-sm"}`}>
        {shown ? shown.label : within ? "Value" : data.loans ? "Assets" : "Net worth"}
      </span>
      <span className={`font-semibold tabular-nums ${detail ? "text-lg" : "text-xl lg:text-2xl"}`}>
        {shown ? (
          <TypeValue of={shown} privacy={privacy} />
        ) : (
          <ShortMoney value={total} privacy={privacy} />
        )}
      </span>
      {shown && <span className="text-sm tabular-nums text-ink-muted">{shown.pct === null ? "—" : `${shown.pct}%`}</span>}
      {shown?.unrealized_gain && !detail && (
        <span className="text-sm">
          <TypeGain of={shown} privacy={privacy} short />
        </span>
      )}
    </ShareRing>
  );
  if (choices.length === 0) return null;
  return (
    <section className="min-w-0 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold tracking-tight">{within ? "What it is made of" : "What you own"}</h2>
        {choices.length > 1 && (
          <SegmentedControl label="Group by" size="sm" value={by} onValueChange={choose} items={choices} />
        )}
      </div>
      {detail ? (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,3fr)] xl:grid-cols-[minmax(0,1fr)_minmax(0,4fr)]">
          <Card className="flex items-center p-4 lg:self-start">{ring}</Card>
          {detail}
        </div>
      ) : (
        <Card className="grid grid-cols-1 items-center gap-x-6 gap-y-4 p-3 sm:p-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2.6fr)]">
          {ring}
          <div ref={list} className="v2-type-frame min-w-0">
            <TypeBars
              title={section.title}
              column={section.column}
              rows={rows}
              colour={swatch}
              total={{ value: total, gain: data.total_gain, gainPct: data.total_gain_pct }}
              active={pointed}
              privacy={privacy}
              onPoint={setPointed}
              onOpen={open}
            />
          </div>
        </Card>
      )}
    </section>
  );
};
