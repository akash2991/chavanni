import React, { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { components } from "../../../api/schema";
import { Button, Callout, Card, IconButton, Input, NativeSelect, Switch } from "../../../components/ui";
import { ArrowDown, ChevronDown, ChevronRight, Pencil, Undo2 } from "../../../components/ui/icons";
import { apiJson } from "../../../lib/api";
import { useLoaded } from "../../hooks/useLoaded";
import {
  bands, day, partLines, segments, shortFund, stateWords, STATES, taxByPerson, thickness,
  type Band, type Box, type Fund, type Group, type Moves, type State,
} from "../../lib/fundMoves";
import { Figure, FigureCard } from "../FigureCard";
import { LoadError } from "../LoadError";
import { ShortMoney } from "../money/ShortMoney";
import "./rebalance.css";

/** The thickest band, of the largest fund in view. */
const THICKEST = 96;
/** Every band alike, when amounts are hidden. */
const HIDDEN = 10;
const ABOUT =
  "Funds are put together when they hold many of the same shares. Which one to keep is your choice: this page only shows what each choice moves and what tax it brings. Gains are at the latest prices.";

type IncomeSaid = components["schemas"]["IncomeDto"];
type Said = { keep: Group["keep"]; fund?: string | null; new_name?: string; label?: string };
type Say = (group: Group, said: Said) => void;
type TaxOf = ReturnType<typeof taxByPerson>;

const Mark: React.FC<{ state: State | "missing" }> = ({ state }) => <span aria-hidden className={`rb-mark rb-${state} mt-1`} />;
const pct = (value: string | null) => (value === null ? "—" : `${Math.round(Number(value))}%`);
const lakh = (rupees: string) => `₹${Number(rupees) / 100000} lakh`;

/** What is saved for a group now, so that naming it doesn't change the choice. */
function saidOf(group: Group): Required<Said> {
  const keep = group.chosen ? group.keep : null;
  const kept = [...group.funds, ...group.other_funds].find((f) => f.instrument_id === group.to_fund);
  return { keep, fund: keep === "fund" ? (kept?.key ?? null) : null, new_name: keep === "new" ? (group.to_name ?? "") : "", label: group.label };
}

const FundBox: React.FC<{
  fund: Fund;
  moves: Moves;
  taxOf: TaxOf;
  family: boolean;
  share: number;
  minHeight: number;
  privacy: boolean;
}> = ({ fund, moves, taxOf, family, share, minHeight, privacy }) => (
  <li data-fund={fund.instrument_id} style={{ minHeight }} className="flex flex-col justify-center rounded-card border border-rule bg-surface-raised px-2.5 py-1.5">
    <div className="flex items-baseline justify-between gap-2">
      <span className="min-w-0 text-sm font-semibold" title={fund.name}>
        {shortFund(fund.name)}
        {fund.lock_in && <span className="ml-1.5 text-xs font-normal text-ink-muted">3-year lock</span>}
      </span>
      <span className="shrink-0 text-sm font-semibold tabular-nums"><ShortMoney value={fund.value} privacy={privacy} /></span>
    </div>
    {/* How big it is, where there are no bands to show it. */}
    {!privacy && <div aria-hidden className="my-1 h-1 rounded-full bg-ink-muted/50 md:hidden" style={{ width: `${Math.max(2, share * 100)}%` }} />}
    <ul className="text-xs text-ink-muted">
      {fund.parts.map((part) => (
        <li key={part.pan_id} className="flex gap-x-2">
          {family && <span className="w-14 shrink-0 truncate text-ink" title={part.label}>{part.label}</span>}
          <span className="min-w-0 flex-1">
            {partLines(part, moves, (when) => taxOf(part.pan_id, when)).map((line, at) => (
              <span key={at} className="flex gap-1.5">
                <Mark state={line.state} />
                <span>
                  {line.value !== null && <><ShortMoney value={line.value} privacy={privacy} />{" "}</>}
                  {line.value !== null ? line.text.charAt(0).toLowerCase() + line.text.slice(1) : line.text}
                </span>
              </span>
            ))}
          </span>
        </li>
      ))}
    </ul>
  </li>
);

const Facts: React.FC<{ fund: Fund; own: boolean; privacy: boolean; onKeep: () => void; busy: boolean }> = ({ fund, own, privacy, onKeep, busy }) => (
  <tr className="border-t border-rule align-top">
    <th scope="row" className="py-1.5 pr-2 text-left font-normal">
      <span className="font-semibold text-ink" title={fund.name}>{shortFund(fund.name)}</span>
      <span className="block text-ink-muted">{fund.lock_in ? "3-year lock on new money" : fund.lock_in === false ? "No lock-in" : "Lock-in not known"}</span>
    </th>
    <td className="py-1.5 pr-2 text-right tabular-nums">
      {fund.cost_pct === null ? "—" : `${Number(fund.cost_pct).toFixed(2)}%`}
      <span className="block text-ink-muted"><ShortMoney value={fund.cost_a_year} privacy={privacy} /></span>
    </td>
    <td className="py-1.5 pr-2 text-right tabular-nums">{own ? pct(fund.in_common_pct) : "—"}</td>
    <td className="py-1.5 pr-2 text-right tabular-nums"><ShortMoney value={fund.gain} privacy={privacy} signed /></td>
    <td className="py-1 text-right">
      <Button size="sm" disabled={busy} aria-label={`Keep ${shortFund(fund.name)}`} onClick={onKeep}>Keep</Button>
    </td>
  </tr>
);

/** The open box of a group nothing was chosen for: what can be kept, with its facts, in the order of the names. */
const Options: React.FC<{ group: Group; privacy: boolean; busy: boolean; say: Say }> = ({ group, privacy, busy, say }) => {
  const [name, setName] = useState("");
  const own = group.funds.filter((f) => f.can_keep);
  const keep = (fund: Fund) => say(group, { keep: "fund", fund: fund.key });
  return (
    <div className="space-y-2 text-xs">
      <h3 className="text-sm font-semibold text-ink">{own.length > 0 ? "Choose one to keep" : "Choose a fund without a lock-in"}</h3>
      {own.length + group.other_funds.length > 0 && (
        <table className="w-full">
          <thead>
            <tr className="text-ink-muted">
              <th scope="col" className="pb-1 text-left font-normal">Fund, by name</th>
              <th scope="col" className="pb-1 pr-2 text-right font-normal">Cost a year</th>
              <th scope="col" className="pb-1 pr-2 text-right font-normal">Same shares</th>
              <th scope="col" className="pb-1 pr-2 text-right font-normal">Gain</th>
              <th scope="col"><span className="sr-only">Choose</span></th>
            </tr>
          </thead>
          <tbody>
            {own.map((fund) => <Facts key={fund.instrument_id} fund={fund} own privacy={privacy} busy={busy} onKeep={() => keep(fund)} />)}
            {group.other_funds.length > 0 && (
              <tr className="border-t border-rule"><th colSpan={5} scope="colgroup" className="pt-2 pb-1 text-left font-normal text-ink-muted">Held, in another group</th></tr>
            )}
            {group.other_funds.map((fund) => <Facts key={fund.instrument_id} fund={fund} own={false} privacy={privacy} busy={busy} onKeep={() => keep(fund)} />)}
          </tbody>
        </table>
      )}
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) say(group, { keep: "new", new_name: name.trim() });
        }}
      >
        <Input size="sm" className="min-w-0 flex-1" aria-label={`A new fund for ${group.label || group.facts}`} placeholder="Or the name of a new fund" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        <Button size="sm" type="submit" disabled={busy || !name.trim()}>Use it</Button>
      </form>
      {group.can_keep_all && <Button size="sm" variant="ghost" disabled={busy} onClick={() => say(group, { keep: "all" })}>Keep all {group.funds.length}</Button>}
    </div>
  );
};

const Target: React.FC<{ group: Group; privacy: boolean; busy: boolean; say: Say; minHeight: number }> = ({ group, privacy, busy, say, minHeight }) => {
  const open = group.keep === null;
  const alone = group.funds.length === 1 && group.keep === "fund" && group.to_fund === group.funds[0].instrument_id;
  return (
    <div
      data-target
      style={{ minHeight }}
      className={`flex flex-col justify-center rounded-card border px-3 py-2 ${open ? "border-dashed border-rule-strong" : "border-rule bg-surface-raised"}`}
    >
      {open ? (
        <Options group={group} privacy={privacy} busy={busy} say={say} />
      ) : (
        <div className="space-y-1">
          <div className="text-xs text-ink-muted">{alone ? "Stays as it is" : group.keep === "all" ? "All stay" : group.keep === "new" ? "Goes to a new fund" : "Goes to"}</div>
          <div className="text-sm font-semibold">
            {group.keep === "all" ? `${group.funds.length} funds, as they are` : shortFund(group.to_name ?? "")}
          </div>
          <div className="text-xs text-ink-muted">
            <ShortMoney value={group.value} privacy={privacy} />
            {!alone && group.keep !== "all" && <> in all, <ShortMoney value={group.free_value} privacy={privacy} /> free now</>}
          </div>
          {group.chosen && (
            <div>
              <Button size="sm" variant="ghost" icon={<Undo2 />} disabled={busy} aria-label={`Change the choice for ${group.label || group.facts}`} onClick={() => say(group, { keep: null })}>
                Change
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

const GroupFlow: React.FC<{
  group: Group;
  moves: Moves;
  taxOf: TaxOf;
  family: boolean;
  perRupee: number;
  largest: number;
  privacy: boolean;
  busy: boolean;
  say: Say;
}> = ({ group, moves, taxOf, family, perRupee, largest, privacy, busy, say }) => {
  const row = useRef<HTMLDivElement>(null);
  const [drawn, setDrawn] = useState<{ bands: Band[]; width: number; height: number } | null>(null);
  const [naming, setNaming] = useState(false);
  const [label, setLabel] = useState(group.label);
  const titleId = useId();
  const sized = useMemo(
    () =>
      group.funds
        .filter((fund) => fund.parts.length > 0)
        .map((fund) => ({
          fund,
          parts: segments(fund).map((s) => ({ state: s.state, size: privacy ? HIDDEN : thickness(s.value, perRupee) })),
        })),
    [group, perRupee, privacy]
  );
  const total = sized.reduce((sum, s) => sum + s.parts.reduce((a, p) => a + p.size, 0), 0);

  useLayoutEffect(() => {
    const el = row.current;
    if (!el) return;
    const measure = () => {
      const svg = el.querySelector<SVGSVGElement>("[data-bands]");
      const target = el.querySelector<HTMLElement>("[data-target]");
      const frame = svg?.getBoundingClientRect();
      if (!frame || !target || frame.width < 8) return setDrawn(null);
      const box = (node: Element): Box => ({ top: node.getBoundingClientRect().top - frame.top, height: node.getBoundingClientRect().height });
      const sources = sized.flatMap(({ fund, parts }) => {
        const node = el.querySelector(`[data-fund="${fund.instrument_id}"]`);
        return node ? [{ id: fund.instrument_id, box: box(node), parts }] : [];
      });
      const next = { bands: bands(sources, box(target), frame.width), width: frame.width, height: frame.height };
      setDrawn((was) => (JSON.stringify(was) === JSON.stringify(next) ? was : next));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    el.querySelectorAll("[data-fund], [data-target]").forEach((node) => watch.observe(node));
    return () => watch.disconnect();
  }, [sized, group]);

  const name = group.label || group.facts;
  return (
    <section aria-labelledby={titleId} className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        {naming ? (
          <form
            className="flex flex-wrap items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              setNaming(false);
              say(group, { ...saidOf(group), label: label.trim() });
            }}
          >
            <Input size="sm" autoFocus aria-label="Name of the group" placeholder={group.facts} maxLength={80} value={label} onChange={(e) => setLabel(e.target.value)} />
            <Button size="sm" type="submit" variant="primary">Save</Button>
            <Button size="sm" variant="ghost" onClick={() => setNaming(false)}>Cancel</Button>
          </form>
        ) : (
          <>
            <h2 id={titleId} className="text-base font-semibold">{name}</h2>
            <IconButton size="sm" label={`Rename: ${name}`} onClick={() => { setLabel(group.label); setNaming(true); }}>
              <Pencil />
            </IconButton>
          </>
        )}
        <span className="text-sm text-ink-muted">
          <ShortMoney value={group.value} privacy={privacy} />
          {group.in_common_pct !== null && ` · ${pct(group.in_common_pct)} of their shares in common`}
          {group.label && group.funds.length > 1 && ` · ${group.facts}`}
        </span>
      </div>
      {group.note && <p className="text-xs text-warning">{group.note}</p>}
      <div ref={row} className="grid grid-cols-1 gap-y-1 md:grid-cols-[minmax(0,6fr)_minmax(3.5rem,2fr)_minmax(0,6fr)] md:items-center">
        <ul aria-label={`Funds held: ${name}`} className="space-y-1.5">
          {sized.map(({ fund, parts }) => (
            <FundBox
              key={fund.instrument_id}
              fund={fund}
              moves={moves}
              taxOf={taxOf}
              family={family}
              share={Number(fund.value ?? 0) / largest}
              minHeight={parts.reduce((a, p) => a + p.size, 0) + 4}
              privacy={privacy}
            />
          ))}
        </ul>
        <svg data-bands aria-hidden className="hidden self-stretch md:block" width="100%" height="100%" preserveAspectRatio="none" viewBox={drawn ? `0 0 ${drawn.width} ${drawn.height}` : undefined}>
          {drawn?.bands.map((band) => <path key={band.key} d={band.d} className={`rb-band rb-${band.state}`} />)}
        </svg>
        <div aria-hidden className="flex justify-center text-ink-muted md:hidden"><ArrowDown className="size-4" /></div>
        <Target group={group} privacy={privacy} busy={busy} say={say} minHeight={total + 16} />
      </div>
    </section>
  );
};

const stepTitles = (moves: Moves): Record<string, string> => ({
  this_year: `By ${day(moves.year_end)}`,
  next_year: `From ${day(moves.next_year_start)}`,
  later: "When the lock ends",
  unknown: "Not known yet",
});

type StepPerson = components["schemas"]["StepPersonDto"];

/** The tax of one person's sales of a year, in words. Never a plain nil while the rebate line isn't checked. */
const TaxWords: React.FC<{ person: StepPerson; line: string; privacy: boolean }> = ({ person, line, privacy }) => {
  if (person.tax === null) return <>tax — ({person.missing})</>;
  const none = Number(person.tax) === 0;
  const gains = <ShortMoney value={person.tax} privacy={privacy} />;
  if (person.income === "unknown") {
    return none ? <>no capital gains tax, but check the {line} line first</> : <>capital gains tax {gains}, and check the {line} line too</>;
  }
  if (person.rebate_tax !== null && Number(person.rebate_tax) > 0) {
    return <>capital gains tax {gains}, and <ShortMoney value={person.rebate_tax} privacy={privacy} /> more income tax as total income crosses {line}</>;
  }
  return <>tax {gains}</>;
};

const Steps: React.FC<{ moves: Moves; family: boolean; privacy: boolean }> = ({ moves, family, privacy }) => {
  if (moves.steps.length === 0) return null;
  const titles = stepTitles(moves);
  const line = lakh(moves.rebate_line);
  return (
    <Card as="section" aria-label="Steps" className="space-y-3 p-3 sm:p-4">
      <h2 className="text-base font-semibold">Steps</h2>
      <ol className="space-y-3">
        {moves.steps.map((step) => (
          <li key={step.when} className="grid gap-x-4 gap-y-1 sm:grid-cols-[9.5rem_minmax(0,1fr)]">
            <div className="flex items-start gap-1.5 text-sm font-semibold">
              <Mark state={step.when === "later" ? "waits" : step.when === "unknown" ? "missing" : step.when} />
              {titles[step.when]}
            </div>
            <ul className="space-y-1.5 text-sm">
              {step.people.map((person) => (
                <li key={person.pan_id}>
                  {family && <span className="font-semibold">{person.label}: </span>}
                  {step.when === "later" || step.when === "unknown" ? null : "sell "}
                  {person.funds.map((fund, at) => (
                    <span key={`${fund.instrument_id}:${fund.reason}`}>
                      {at > 0 && "; "}
                      {shortFund(fund.name)} <ShortMoney value={fund.value} privacy={privacy} />
                      {fund.first && fund.last && ` (${fund.reason === "short" ? "a year old " : ""}${fund.first === fund.last ? day(fund.first) : `${day(fund.first)} to ${day(fund.last)}`})`}
                      {step.when === "unknown" && fund.reason ? ` — ${fund.reason}` : ""}
                      {/* Where it goes, once for a run of funds that go to the same place. */}
                      {person.funds[at + 1]?.to_name !== fund.to_name || at === person.funds.length - 1 ? (
                        <>{" → "}{fund.to_name ? shortFund(fund.to_name) : <span className="text-ink-muted">a fund not chosen yet</span>}</>
                      ) : null}
                    </span>
                  ))}
                  {(step.when === "this_year" || step.when === "next_year") && (
                    <span className="text-ink-muted">
                      {". Gain "}<ShortMoney value={person.gain} privacy={privacy} signed />{", "}
                      <TaxWords person={person} line={line} privacy={privacy} />
                      {person.loss_used && <>{". Uses up "}<ShortMoney value={person.loss_used} privacy={privacy} />{" of this year's loss before the tax-free limit"}</>}
                      {person.note && <>. {person.note}</>}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
      {moves.losses.filter((x) => Number(x.used) === 0).map((x) => (
        <p key={x.pan_id} className="text-xs text-ink-muted">
          {family ? `${x.label}'s` : "The"} sales are placed after {day(moves.year_end)}: this year they would use up{" "}
          <ShortMoney value={x.used_at_once} privacy={privacy} /> of a loss already made, before the tax-free limit. Kept, the loss can be carried forward.
        </p>
      ))}
      <p className="text-xs text-ink-muted">The money stays with the same person. {moves.rebate_note}</p>
    </Card>
  );
};

/** One line per person: what they earn in the year besides these gains, which decides whether a tax-free gain costs the rebate. */
const IncomeLine: React.FC<{
  said: IncomeSaid;
  line: string;
  from: string;
  privacy: boolean;
  busy: boolean;
  save: (kind: string, amount: string | null, nextAmount: string | null) => void;
}> = ({ said, line, from, privacy, busy, save }) => {
  const [kind, setKind] = useState(said.kind);
  const [amount, setAmount] = useState(said.amount ?? "");
  const [later, setLater] = useState(said.next_amount ?? "");
  // Hidden amounts can't be typed over, so what is saved stays.
  const next = privacy ? said.next_amount : later.trim() || null;
  return (
    <form
      className="flex flex-wrap items-center gap-2 text-sm"
      onSubmit={(e) => {
        e.preventDefault();
        save(kind, kind === "amount" ? amount : null, next);
      }}
    >
      <span className="w-16 shrink-0 truncate font-semibold" title={said.label}>{said.label}</span>
      <NativeSelect
        size="sm"
        fullWidth={false}
        aria-label={`Income of ${said.label} this year besides these gains`}
        value={kind}
        disabled={busy}
        onChange={(e) => {
          const chosen = e.target.value as IncomeSaid["kind"];
          setKind(chosen);
          if (chosen !== "amount") save(chosen, null, next);
        }}
      >
        <option value="unknown">Not known</option>
        <option value="amount">About this much</option>
        <option value="above">Well above {line}</option>
      </NativeSelect>
      {privacy ? (kind === "amount" || said.next_amount !== null) && <span className="text-ink-muted">Amount hidden</span> : (
        <>
          {kind === "amount" && (
            <Input size="sm" className="w-32" inputMode="numeric" aria-label={`Rupees a year, ${said.label}`} placeholder="Rupees a year" value={amount} onChange={(e) => setAmount(e.target.value)} />
          )}
          <label className="flex items-center gap-2 text-ink-muted">
            From {from}
            <Input size="sm" className="w-32" inputMode="numeric" aria-label={`Rupees a year from ${from}, ${said.label}`} placeholder="The same" value={later} onChange={(e) => setLater(e.target.value)} />
          </label>
          <Button size="sm" type="submit" disabled={busy || (kind === "amount" && !amount.trim())}>Save</Button>
        </>
      )}
    </form>
  );
};

/** The same facts as the picture, for a screen reader. */
const FactsTable: React.FC<{ moves: Moves; taxOf: TaxOf; privacy: boolean }> = ({ moves, taxOf, privacy }) => (
  <div className="sr-only">
  <table>
    <caption>Each fund, whose it is, when it can move and where it goes</caption>
    <thead>
      <tr><th scope="col">Group</th><th scope="col">Fund</th><th scope="col">Whose</th><th scope="col">Value</th><th scope="col">When it can move</th><th scope="col">Goes to</th></tr>
    </thead>
    <tbody>
      {moves.groups.flatMap((group) =>
        group.funds.flatMap((fund) =>
          fund.parts.map((part) => (
            <tr key={`${fund.instrument_id}:${part.pan_id}`}>
              <td>{group.label || group.facts}</td>
              <th scope="row">{shortFund(fund.name)}</th>
              <td>{part.label}</td>
              <td><ShortMoney value={part.value} privacy={privacy} /></td>
              <td>
                {partLines(part, moves, (when) => taxOf(part.pan_id, when)).map((line, at) => (
                  <span key={at}>{at > 0 && "; "}{line.value !== null && <><ShortMoney value={line.value} privacy={privacy} />{" "}</>}{line.text}</span>
                ))}
              </td>
              <td>{group.keep === "all" || part.when === "stays" ? "Stays" : group.keep === null ? "Not chosen yet" : shortFund(group.to_name ?? "")}</td>
            </tr>
          ))
        )
      )}
    </tbody>
  </table>
  </div>
);

/** Rebalance, on Mutual funds: the funds held on the left, where each group goes on the right, and the tax of the move. */
const Rebalance: React.FC<{ panId: string; token: unknown; privacy: boolean }> = ({ panId, token, privacy }) => {
  const { data, failed, retry } = useLoaded<Moves>(`/api/fund-moves${panId ? `?pan_id=${encodeURIComponent(panId)}` : ""}`, token);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [incomeOpen, setIncomeOpen] = useState(false);
  const incomeId = useId();
  const taxOf = useMemo(() => taxByPerson(data?.steps ?? []), [data]);
  if (failed) return <LoadError title="Rebalance could not be loaded" message={failed} onRetry={retry} />;
  if (!data) return <div className="min-h-dvh" />;

  const put = async (path: string, body: unknown) => {
    setBusy(true);
    setError(null);
    try {
      await apiJson(path, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      retry();
    } catch (err) {
      setError(err instanceof Error ? err.message : "It couldn't be saved.");
    } finally {
      setBusy(false);
    }
  };
  const say: Say = (group, said) =>
    void put(`/api/fund-moves/groups/${encodeURIComponent(group.key)}`, { fund: null, new_name: "", label: group.label, ...said });

  const family = panId === "";
  if (data.funds_now < 2) return <p className="text-sm text-ink-muted">Fewer than two funds of Indian shares are held here, so there is nothing to bring together.</p>;
  const largest = Math.max(1, ...data.groups.flatMap((g) => g.funds.map((f) => Number(f.value ?? 0))));
  const words = stateWords(data);
  const shown = new Set(data.groups.flatMap((g) => g.funds.flatMap((f) => segments(f).map((s) => s.state))));
  const line = lakh(data.rebate_line);
  const unchecked = data.line_unchecked.map((p) => p.label).join(", ");
  return (
    <section aria-label="Rebalance" className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <FigureCard label="Funds" figure={<Figure>{data.funds_now} → {data.funds_after ?? "—"}</Figure>}>
          <p className="text-xs text-ink-muted">
            {data.to_choose > 0 ? `Choose in ${data.to_choose} ${data.to_choose === 1 ? "group" : "groups"} to see how many are left.` : "Once everything has moved."}
          </p>
        </FigureCard>
        <FigureCard label="Can move with no capital gains tax" figure={<Figure><ShortMoney value={data.no_tax_value} privacy={privacy} reach /></Figure>}>
          <p className="text-xs text-ink-muted">
            Of <ShortMoney value={data.moving_value} privacy={privacy} /> that is free now and moves, over two tax years.
          </p>
        </FigureCard>
        <FigureCard label="Tax on what moves" figure={<Figure><ShortMoney value={data.tax_split} privacy={privacy} reach /></Figure>}>
          <p className="text-xs text-ink-muted">
            Split over two tax years. All at once: <ShortMoney value={data.tax_at_once} privacy={privacy} />.
          </p>
        </FigureCard>
      </div>
      {data.line_unchecked.length > 0 && (
        <Callout tone="warning" title={`Check the ${line} line first${family ? `: ${unchecked}` : ""}`}>
          A tax-free gain still counts as income. If it takes the year's total over {line}, the new regime's rebate goes and income tax comes
          back. Open Income, below, to see it.
        </Callout>
      )}
      {data.not_known.length > 0 && (
        <p className="text-xs text-warning">
          The figures leave out {data.not_known.map((p) => p.label).join(" and ")}: {data.not_known[0].why.replace(/^\d+ of this year's sales (have|are)/, "some sales of this year $1")} The
          Tax page lists them.
        </p>
      )}
      {!data.any_list && (
        <Callout tone="warning" title="No fund has its list of shares yet">
          Funds can't be put together until the lists are loaded. Sync, in the menu, loads them.
        </Callout>
      )}
      {error && <Callout tone="error">{error}</Callout>}
      <Card className="space-y-5 p-3 sm:p-4">
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
          <ul aria-label="Key" className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted">
            {STATES.filter((s) => shown.has(s)).map((state) => (
              <li key={state} className="flex gap-1.5"><Mark state={state} />{words[state]}</li>
            ))}
          </ul>
          <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
            <Button
              size="sm"
              variant="ghost"
              aria-expanded={incomeOpen}
              aria-controls={incomeId}
              icon={incomeOpen ? <ChevronDown /> : <ChevronRight />}
              onClick={() => setIncomeOpen((open) => !open)}
            >
              Income
            </Button>
            <Switch
              checked={data.elss_out}
              disabled={busy}
              onCheckedChange={(on) => void put("/api/fund-moves/setting", { elss_out: on })}
              label={<span className="text-sm">Move ELSS out as it unlocks</span>}
              description="Tax-saving money goes to a fund without a lock-in."
            />
          </div>
        </div>
        {incomeOpen && (
          <div id={incomeId} className="space-y-2 rounded-card border border-rule p-3">
            <p className="text-xs text-ink-muted">
              Income this year besides these gains, for each person. It decides whether a tax-free gain takes them over the {line} line.
              Give next year's only where it differs.
            </p>
            {data.incomes.map((said) => (
              <IncomeLine
                key={`${said.pan_id}:${said.kind}:${said.amount}:${said.next_amount}`}
                said={said}
                line={line}
                from={day(data.next_year_start)}
                privacy={privacy}
                busy={busy}
                save={(kind, amount, next_amount) => void put(`/api/fund-moves/income/${encodeURIComponent(said.pan_id)}`, { kind, amount, next_amount })}
              />
            ))}
          </div>
        )}
        <svg aria-hidden width="0" height="0" className="absolute">
          <defs>
            <pattern id="rb-hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="5" className="rb-hatch-line" />
            </pattern>
          </defs>
        </svg>
        <div className="hidden grid-cols-[minmax(0,6fr)_minmax(3.5rem,2fr)_minmax(0,6fr)] text-xs font-semibold text-ink-muted md:grid">
          <span>Held now</span><span /><span>Where it goes</span>
        </div>
        {data.groups.map((group) => (
          <GroupFlow
            key={group.key}
            group={group}
            moves={data}
            taxOf={taxOf}
            family={family}
            perRupee={THICKEST / largest}
            largest={largest}
            privacy={privacy}
            busy={busy}
            say={say}
          />
        ))}
        <p className="text-xs text-ink-muted">{ABOUT}</p>
      </Card>
      <Steps moves={data} family={family} privacy={privacy} />
      <FactsTable moves={data} taxOf={taxOf} privacy={privacy} />
    </section>
  );
};

export default Rebalance;
