import React, { useEffect, useRef, useState } from "react";
import { Rupees } from "../bank/bankShared";
import { EmptyState } from "../../../components/common/EmptyState";
import { FilesLink } from "../FilesLink";
import { LoadError } from "../LoadError";
import { Badge, Button, Callout, Card, Select } from "../../../components/ui";
import { useLoaded } from "../../hooks/useLoaded";
import { count } from "../bank/bankText";
import { ShareBar } from "../drawings";
import { Fact, FigureCard } from "../FigureCard";
import { BrokerFunds, Loops, Missing } from "./Details";
import { Fold } from "./Fold";
import { Items } from "./Items";
import { OpenGroups } from "./OpenGroups";
import { STATE, type Reconcile } from "./reconcileText";
import { SectionStrip } from "../SectionStrip";
import { useSection } from "../../lib/section";

const PARTS = ["look", "people", "missing", "rest"] as const;
type Part = (typeof PARTS)[number] | "units";

type Standing = Reconcile["total"];

const n = (value: number) => value.toLocaleString("en-IN");

/** How much of what a statement covers is matched, by number of entries. */
const matchedShare = (s: Standing) => (s.matched / Math.max(1, s.matched + s.to_look_at + s.unchecked)) * 100;

const Big: React.FC<{ children: React.ReactNode; className?: string }> = ({ children, className = "" }) => (
  <div className={`font-serif-display text-3xl leading-none font-semibold tracking-tight tabular-nums ${className}`}>
    {children}
  </div>
);

const Headline: React.FC<{ total: Standing; needed: number; privacy: boolean }> = ({ total, needed, privacy }) => (
  <section aria-label="At a glance" className="grid grid-cols-2 gap-3 lg:grid-cols-[minmax(0,1.6fr)_repeat(2,minmax(0,1fr))]">
    <FigureCard strong label="Matched" className="col-span-2 lg:col-span-1" figure={<Big className="py-2">{n(total.matched)}</Big>}>
      <p className="text-sm text-ink-muted">
        <Rupees value={total.matched_amount} privacy={privacy} whole /> found on both sides
      </p>
    </FigureCard>
    <FigureCard label="To look at" figure={<Big className="py-1">{n(total.to_look_at)}</Big>}>
      <p className="text-sm text-ink-muted">
        {total.to_look_at === 0 ? "Nothing is open" : "Grouped by what fixes them"}
      </p>
    </FigureCard>
    <FigureCard label="Statement missing" figure={<Big className="py-1">{n(total.unchecked)}</Big>}>
      <p className="text-sm text-ink-muted">
        <Rupees value={total.unchecked_amount} privacy={privacy} whole />
        {needed > 0 && ` · ${count(needed, "statement")} needed`}
      </p>
    </FigureCard>
  </section>
);

const PersonCard: React.FC<{
  person: Reconcile["people"][number];
  chosen: boolean;
  privacy: boolean;
  onChoose: () => void;
}> = ({ person: p, chosen, privacy, onChoose }) => (
  <FigureCard
    label={p.owner_label}
    action={
      p.to_look_at === 0 && (
        <Badge tone={p.unchecked === 0 ? "gain" : "neutral"}>{p.unchecked === 0 ? "All matched" : "Nothing open"}</Badge>
      )
    }
    className={`h-full ${chosen ? "outline-2 outline-accent" : ""}`}
    figure={<div className="text-xl font-semibold tabular-nums">{p.to_look_at > 0 ? `${n(p.to_look_at)} to look at` : "0 to look at"}</div>}
    footer={
      p.to_look_at > 0 && (
        <Button
          variant="link"
          size="sm"
          aria-pressed={chosen}
          aria-label={chosen ? `Show everyone, not only ${p.owner_label}` : `Show these: ${p.owner_label}`}
          onClick={onChoose}
        >
          {chosen ? "Show everyone" : "Show these"}
        </Button>
      )
    }
  >
    <ShareBar pct={matchedShare(p)} />
    <dl className="flex flex-wrap justify-between gap-x-4 gap-y-1 text-sm">
      <Fact name="Matched">
        {n(p.matched)} · <Rupees value={p.matched_amount} privacy={privacy} whole />
      </Fact>
      {p.unchecked > 0 && <Fact name="Statement missing">{n(p.unchecked)}</Fact>}
    </dl>
  </FigureCard>
);

/** Every investment against its bank payment, both ways: what matched, what is open, what is missing. */
export const BankMatches: React.FC<{
  owner: string;
  privacy: boolean;
  /** Units is a part of this page with an older address of its own, `view=units`. */
  view: "bank" | "units";
  onView: (view: "bank" | "units") => void;
  units: React.ReactNode;
  unitMismatches?: number;
}> = ({ owner, privacy, view, onView, units, unitMismatches }) => {
  const [bankPart, setBankPart] = useSection("reconcile", PARTS);
  const [fy, setFy] = useState("");
  const [provider, setProvider] = useState("");
  const [person, setPerson] = useState("");
  const [refreshToken, setRefreshToken] = useState(0);
  // Choosing a person replaces the cards with that person's list, so the focus goes to its title.
  const openTitle = useRef<HTMLHeadingElement>(null);
  const toTitle = useRef(false);
  useEffect(() => {
    if (!toTitle.current || !openTitle.current) return;
    toTitle.current = false;
    openTitle.current.focus({ preventScroll: true });
  }, [bankPart, person]);
  const query = { owner, fy, provider };
  const qs = new URLSearchParams({ limit: "0" });
  for (const [key, value] of Object.entries(query)) if (value) qs.set(key, value);
  const { data: loaded, failed, retry } = useLoaded<Reconcile>(`/api/bank/reconcile?${qs}`, refreshToken);
  const [last, setLast] = useState<{ owner: string; data: Reconcile } | null>(null);
  if (loaded && loaded !== last?.data) setLast({ owner, data: loaded });
  // Another filter loads over the old figures, dimmed; another person's figures never stay.
  const data = loaded ?? (last?.owner === owner ? last.data : null);
  const unitsItem = { value: "units" as const, label: "Units", count: unitMismatches || undefined };
  const choose = (next: Part) => {
    onView(next === "units" ? "units" : "bank");
    if (next !== "units") setBankPart(next);
  };
  if (failed || !data || !data.has_statements) {
    // Nothing of the bank's to compare, yet the units check still works.
    return (
      <>
        <SectionStrip<Part>
          level="inner"
          label="Parts of Reconcile"
          current={view === "units" ? "units" : "look"}
          onChoose={choose}
          items={[{ value: "look", label: "Bank and investments" }, unitsItem]}
        />
        {view === "units" ? (
          units
        ) : failed ? (
          <LoadError title="The comparison couldn't be loaded" message={failed} onRetry={retry} />
        ) : !data ? (
          <Card className="h-64 animate-pulse" aria-busy="true" />
        ) : (
          <EmptyState title="No bank statements yet" action={<FilesLink tab="bank" />}>
            Add your bank statements to check every investment and withdrawal against its payment. Nothing has
            been checked yet, so no result is good or bad.
          </EmptyState>
        )}
      </>
    );
  }
  const chosen = data.people.find((p) => p.owner_id === person && p.to_look_at > 0);
  const groups = data.groups.filter((g) => !chosen || g.owner_ids.includes(chosen.owner_id));
  const open = groups.filter((g) => g.needs_attention);
  const settled = groups.filter((g) => !g.needs_attention);
  const settledCount = settled.reduce((sum, g) => sum + g.count, 0);
  const lists = { refreshToken, privacy, onChanged: () => setRefreshToken((t) => t + 1) };
  const byPerson = !owner && data.people.length > 1;
  const part: Part = view === "units" ? "units" : bankPart === "people" && !byPerson ? "look" : bankPart;
  const restCount = data.total.matched + data.total.unchecked + settledCount;
  return (
    <div className={`space-y-4 ${loaded ? "" : "opacity-60"}`} aria-busy={!loaded}>
      <div className="space-y-3">
        {data.problems.length > 0 && (
          <Callout tone="error" title="US deposits aren't compared: the saved list has a problem">
            {data.problems.join(" ")}
          </Callout>
        )}
        <Headline total={data.total} needed={data.missing.length} privacy={privacy} />
      </div>
      <SectionStrip<Part>
        level="inner"
        label="Parts of Reconcile"
        current={part}
        onChoose={choose}
        items={[
          { value: "look", label: "To look at", count: open.reduce((sum, g) => sum + g.count, 0) },
          ...(byPerson ? [{ value: "people" as const, label: "By person", count: data.people.length }] : []),
          { value: "missing", label: "Statements needed", count: data.missing.length },
          { value: "rest", label: "Everything else", count: restCount },
          unitsItem,
        ]}
      />
      {part !== "units" && (
        <div className="grid grid-cols-2 gap-2 sm:flex">
        <Select
          label="Financial year"
          className="sm:w-44"
          value={fy}
          onValueChange={setFy}
          options={[{ value: "", label: "All years" }, ...data.years.map((y) => ({ value: y, label: `FY ${y}` }))]}
        />
        <Select
          label="Provider"
          className="sm:w-64"
          value={provider}
          onValueChange={setProvider}
          options={[
            { value: "", label: "All providers" },
            ...data.providers.map((p) => ({ value: p.name, label: p.name })),
            ...(provider && !data.providers.some((p) => p.name === provider) ? [{ value: provider, label: provider }] : []),
          ]}
        />
      </div>
      )}
      {part === "units" && units}
      {part === "people" && byPerson && (
        <section className="min-w-0 space-y-2">
          <h2 className="sr-only">By person</h2>
          <ul className="grid grid-cols-2 gap-3 xl:grid-cols-3">
            {data.people.map((p) => (
              <li key={p.owner_id} className="min-w-0">
                <PersonCard
                  person={p}
                  chosen={p.owner_id === chosen?.owner_id}
                  privacy={privacy}
                  onChoose={() => {
                    const leaving = p.owner_id === chosen?.owner_id;
                    setPerson(leaving ? "" : p.owner_id);
                    if (leaving) return;
                    toTitle.current = true;
                    setBankPart("look");
                  }}
                />
              </li>
            ))}
          </ul>
        </section>
      )}
      {part === "look" && (
      <section className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center gap-x-3">
          <h2 ref={openTitle} tabIndex={-1} className={chosen ? "text-lg font-semibold tracking-tight" : "sr-only"}>
            To look at{chosen && ` · ${chosen.owner_label}`}
          </h2>
          {chosen && (
            <Button variant="link" size="sm" onClick={() => setPerson("")}>
              Show everyone
            </Button>
          )}
        </div>
        {open.length > 0 ? (
          <OpenGroups key={chosen?.owner_id ?? ""} groups={open} query={query} {...lists} />
        ) : (
          <p className="text-sm text-ink-muted">Nothing needs a look.</p>
        )}
      </section>
      )}
      {part === "missing" && (data.missing.length > 0 ? <Missing rows={data.missing} privacy={privacy} /> : <p className="text-sm text-ink-muted">No statement is missing.</p>)}
      {part === "rest" && (
      <section className="min-w-0 space-y-2">
        <h2 className="sr-only">Everything else</h2>
        <Card>
          <Fold title="Matched" detail="Investments with their bank payments" end={n(data.total.matched)}>
            <Items label="Matched" query={{ ...query, show: "matched" }} {...lists} />
          </Fold>
          <Fold title="Statement missing" detail="Neither right nor wrong until then" end={n(data.total.unchecked)}>
            <Items label="Statement missing" query={{ ...query, show: "not_checkable" }} {...lists} />
          </Fold>
          {settled.length > 0 && (
            <Fold title="Nothing to do" detail="Small differences with a known reason" end={n(settledCount)}>
              <div className="p-3">
                <OpenGroups groups={settled} query={query} {...lists} />
              </div>
            </Fold>
          )}
          <Fold title="By provider" detail="Entries matched, open and without a statement" end={n(data.providers.length)}>
            <ul aria-label="By provider" className="text-sm">
              {data.providers.map((p) => (
                <li
                  key={p.name}
                  className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-rule px-3 py-2 first:border-t-0 sm:px-4"
                >
                  <span className="font-semibold">{p.name}</span>
                  <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-ink-muted">
                    {n(p.matched)} matched · {n(p.open)} open · {n(p.not_checkable)} without a statement
                    <Badge tone={STATE[p.state].tone}>{STATE[p.state].label}</Badge>
                  </span>
                </li>
              ))}
            </ul>
          </Fold>
          <Fold title="By person and year" detail="Totals on both sides, and their difference" end={n(data.loops.length)}>
            <Loops loops={data.loops} privacy={privacy} />
          </Fold>
          <Fold
            title="Family transfers"
            detail="Money moved between your own accounts"
            end={n(data.family.both_sides_count + data.family.one_side_count)}
          >
            <dl className="grid grid-cols-2 gap-3 px-3 py-2.5 text-sm sm:px-4">
              <Fact name="Both sides found">
                {n(data.family.both_sides_count)} · <Rupees value={data.family.both_sides_amount} privacy={privacy} whole />
              </Fact>
              <Fact name="Other side not seen">
                {n(data.family.one_side_count)} · <Rupees value={data.family.one_side_amount} privacy={privacy} whole />
              </Fact>
            </dl>
          </Fold>
        </Card>
      </section>
      )}
      {part === "rest" && data.broker_funds.length > 0 && <BrokerFunds rows={data.broker_funds} privacy={privacy} />}
    </div>
  );
};
