import React, { useState } from "react";
import type { components } from "../../api/schema";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button, Callout, Card, IconButton, SegmentedControl } from "../../components/ui";
import { ChevronDown, ChevronRight } from "../../components/ui/icons";
import { formatDayMonth } from "../../lib/istDate";
import { chartSwatches } from "../../lib/overview";
import { maskQualityText } from "../../lib/quality";
import { useLoaded } from "../hooks/useLoaded";
import { useRemembered } from "../hooks/useRemembered";
import { count, dayRange } from "./bank/bankText";
import { LoadError } from "./LoadError";
import { ShortMoney } from "./money/ShortMoney";

type Jewels = components["schemas"]["JewelleryResponse"];
type Shop = Jewels["shops"][number];
type Purchase = Shop["purchases"][number];
type Item = Purchase["items"][number];
type Parts = Purchase["money"];
type Weight = Purchase["weights"][number];
type Use = Shop["scheme"][number];
type Paid = Use["rest"][number];
type Gain = Shop["returns"]["everything"];

const VIEWS = ["purchases", "scheme"] as const;

/** Rows shown at first. */
const FIRST = 5;

/** What the money went to, which comes to the total. Each keeps its colour in the figures and the bar. */
const PARTS = [
  { id: "gold", name: "Gold" },
  { id: "stones", name: "Stones" },
  { id: "making", name: "Making charge" },
  { id: "tax", name: "Tax" },
  { id: "other", name: "Not gold" },
] as const;
type PartId = (typeof PARTS)[number]["id"];
const swatch = (id: PartId) => chartSwatches[PARTS.findIndex((p) => p.id === id) % chartSwatches.length];
const Dot: React.FC<{ of: PartId }> = ({ of }) => <span aria-hidden className={`size-2 shrink-0 rounded-full ${swatch(of)}`} />;

const isZero = (amount: string) => Number(amount) === 0;

/** An amount in a row: a dash for a part that the piece doesn't have. */
const Amount: React.FC<{ value: string; privacy: boolean }> = ({ value, privacy }) =>
  isZero(value) ? <span className="text-ink-muted">–</span> : <Money value={value} privacy={privacy} decimals={2} />;

const WAYS: Record<Paid["by"], string> = {
  scheme: "scheme money", card: "card", cash: "cash", old_gold: "old gold", voucher: "vouchers", round_off: "rounding",
};
/** "₹1,80,000 cash, ₹16,190 card" */
const Ways: React.FC<{ of: Paid[]; privacy: boolean }> = ({ of, privacy }) => (
  <>
    {of.map(({ by, amount }, i) => (
      <React.Fragment key={by}>
        {i > 0 && ", "}
        <span className="whitespace-nowrap"><Money value={amount} privacy={privacy} /> {WAYS[by]}</span>
      </React.Fragment>
    ))}
  </>
);

/** How the person said an invoice was really paid, and what it prints. */
const saidOf = (p: Purchase, privacy: boolean) =>
  [...new Set(p.said_paid.map((s) => s.instead_of))].map((printed) => (
    <React.Fragment key={printed}>
      You said <Ways of={p.said_paid.filter((s) => s.instead_of === printed)} privacy={privacy} />. The invoice says {WAYS[printed]}.
    </React.Fragment>
  ));

const Tile: React.FC<{
  name: string; part?: PartId; figure: React.ReactNode; share?: string; large?: boolean; children?: React.ReactNode;
}> = ({ name, part, figure, share, large = false, children }) => (
  <div role="group" aria-label={name} className="min-w-0">
    <div className="flex items-center gap-1.5 text-sm text-ink-muted">
      {part && <Dot of={part} />}
      {name}
    </div>
    <div className="flex flex-wrap items-baseline gap-x-2 tabular-nums">
      <span className={`font-semibold ${large ? "text-2xl" : "text-lg sm:text-xl"}`}>{figure}</span>
      {share && <span className="text-sm text-ink-muted">{share}%</span>}
    </div>
    {children && <p className="text-xs text-ink-muted">{children}</p>}
  </div>
);

const Totals: React.FC<{ total: Shop["total"]; privacy: boolean }> = ({ total, privacy }) => {
  const { money, shares } = total;
  const ways = ([["cash", total.cash], ["old_gold", total.old_gold], ["voucher", total.vouchers]] as const)
    .filter(([, amount]) => !isZero(amount)).map(([by, amount]) => ({ by, amount }));
  const part = (id: Exclude<PartId, "other">, children?: React.ReactNode) => (
    <Tile
      name={PARTS.find((p) => p.id === id)!.name}
      part={id}
      figure={<ShortMoney reach value={money[id]} privacy={privacy} />}
      share={shares[id]}
    >
      {children}
    </Tile>
  );
  const stones = [
    !isZero(total.diamond_carats) && `${total.diamond_carats} carat of diamonds`,
    !isZero(money.other_stones) && <><ShortMoney value={money.other_stones} privacy={privacy} /> other</>,
  ].filter((x) => x !== false);
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3 xl:grid-cols-6">
        <Tile large name="Total paid" figure={<ShortMoney reach value={money.total} privacy={privacy} />}>
          {ways.length > 0 && <>with <Ways of={ways} privacy={privacy} /></>}
        </Tile>
        {part("gold")}
        {part("stones", stones.length > 0 && stones.map((s, i) => <React.Fragment key={i}>{i > 0 && ", "}{s}</React.Fragment>))}
        {part("making")}
        {part("tax")}
        <Tile name="Weight in 22 carat" figure={`${total.grams_22} g`}>
          {!isZero(total.grams_unknown) && `and ${Number(total.grams_unknown)} g of unknown purity`}
        </Tile>
      </div>
      <div className="space-y-1.5">
        <div aria-hidden className="flex h-3 gap-px overflow-hidden rounded-full">
          {PARTS.filter((p) => !isZero(money[p.id])).map((p) => (
            <div key={p.id} className={swatch(p.id)} style={{ flex: `${Math.max(0, Number(money[p.id]))} 0 0` }} />
          ))}
        </div>
        {!isZero(money.other) && (
          <p className="flex items-center gap-1.5 text-sm">
            <Dot of="other" />
            <span className="text-ink-muted">Not gold</span> <ShortMoney value={money.other} privacy={privacy} />
          </p>
        )}
      </div>
    </div>
  );
};

const GainRow: React.FC<{ name: string; of: Gain; quiet?: boolean; privacy: boolean }> = ({ name, of, quiet = false, privacy }) => (
  <tr className={quiet ? "text-sm text-ink-muted" : "font-semibold"}>
    <th scope="row" className="py-1 pr-1 text-left font-[inherit] sm:pr-2">{name}</th>
    <td className="px-1 py-1 text-right sm:px-2"><ShortMoney value={of.cost} privacy={privacy} /></td>
    <td className="px-1 py-1 text-right sm:px-2"><Money value={of.gain} pct={of.gain_pct} signed wrapPct className="justify-end" privacy={privacy} /></td>
    <td className="py-1 pl-1 text-right sm:pl-2"><ReturnBadge kind="XIRR" ratePct={of.xirr_pct} annualised={of.xirr_annualised} compact /></td>
  </tr>
);

/** What the gold is worth now, against all that was paid and against the gold alone. */
const Returns: React.FC<{ of: Shop["returns"]; held: boolean; privacy: boolean }> = ({ of, held, privacy }) => (
  <div className="flex flex-wrap items-center gap-x-10 gap-y-2 border-t border-rule pt-3">
    <Tile name="Gold worth now" figure={<ShortMoney reach value={of.worth} privacy={privacy} />}>
      {of.worth === null && held && "The holding has no price yet."}
    </Tile>
    <div className="min-w-0 max-sm:w-full">
      <table className="tabular-nums max-sm:w-full" aria-label="Gain on this jewellery">
        <thead>
          <tr className="text-xs text-ink-muted [&>th]:font-normal">
            <td />
            <th className="px-1 text-right sm:px-2">Cost</th>
            <th className="px-1 text-right sm:px-2">Gain</th>
            <th className="pl-1 text-right sm:pl-2">XIRR</th>
          </tr>
        </thead>
        <tbody>
          <GainRow name="Everything paid" of={of.everything} privacy={privacy} />
          <GainRow quiet name="Gold only" of={of.gold_only} privacy={privacy} />
        </tbody>
      </table>
      <p className="pt-1 text-xs text-ink-muted">Stones, making charge and tax count as lost.</p>
    </div>
  </div>
);

/** The first few rows, and what shows the others. */
function useFirst<T>(rows: T[]): [T[], React.ReactNode] {
  const [all, setAll] = useState(false);
  return [
    all ? rows : rows.slice(0, FIRST),
    rows.length > FIRST && (
      <Button size="sm" variant="ghost" aria-expanded={all} onClick={() => setAll(!all)}>
        {all ? "Show fewer" : `Show all ${rows.length}`}
      </Button>
    ),
  ];
}

const purity = (w: Pick<Weight, "carat">) => (w.carat === null ? "purity not known" : `${w.carat}K`);

/** One line for each purity, as 18 and 22 carat have a rate of their own. */
const Lines: React.FC<{ of: Weight[]; children: (w: Weight) => React.ReactNode }> = ({ of, children }) =>
  of.length === 0 ? <span className="text-ink-muted">–</span> : (
    <>{of.map((w) => <div key={`${w.carat} ${w.rate}`} className="whitespace-nowrap">{children(w)}</div>)}</>
  );
const weightLines = (of: Weight[]) => (
  <Lines of={of}>{(w) => <>{w.grams} g <span className="text-xs text-ink-muted">{purity(w)}</span></>}</Lines>
);

interface Row {
  weights: Weight[];
  money: Parts;
  grams22: string | null;
  /** A total has no rate, and an item no tax or total of its own. */
  is?: "item" | "total";
}

/**
 * A purchase the way a jeweller works it out: weight times rate is the gold, and with stones, making
 * and tax it comes to the total. The weight in 22 carat stands apart, after it.
 */
const columns = ({ weights, money, grams22, is }: Row, privacy: boolean) => [
  { name: "Gold weight", cell: weightLines(weights) },
  {
    name: "Rate, a gram",
    cell: is === "total" ? null : (
      <Lines of={weights}>{(w) => (w.rate === null ? "–" : <Money value={w.rate} privacy={privacy} decimals={0} />)}</Lines>
    ),
  },
  { name: "Gold value", cell: <Amount value={money.gold} privacy={privacy} /> },
  { name: "Diamonds, stones", cell: <Amount value={money.stones} privacy={privacy} /> },
  {
    name: "Making charge",
    cell: (
      <>
        <Amount value={money.making_and_other} privacy={privacy} />
        {!isZero(money.other) && (
          <div className="text-xs whitespace-normal text-ink-muted">
            {money.other === money.making_and_other ? "not gold" : <><Amount value={money.other} privacy={privacy} /> not gold</>}
          </div>
        )}
      </>
    ),
  },
  { name: "Tax, 3%", cell: is === "item" ? null : <Amount value={money.tax} privacy={privacy} /> },
  { name: "Total", cell: is === "item" ? null : <span className="font-semibold"><Amount value={money.total} privacy={privacy} /></span> },
  { name: "In 22 carat", cell: grams22 === null || isZero(grams22) ? <span className="text-ink-muted">–</span> : `${grams22} g` },
];

const Opener: React.FC<{ of: Purchase; open: boolean; onToggle: () => void }> = ({ of, open, onToggle }) => (
  <IconButton size="sm" label={`Items bought on ${formatDayMonth(of.day)}, ${of.number}`} aria-expanded={open} onClick={onToggle}>
    {open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
  </IconButton>
);

const itemName = (i: Item) => (i.pieces > 1 ? `${i.pieces} × ${i.what}` : i.what);
const itemRow = (i: Item): Row => ({
  weights: i.grams === null ? [] : [{ carat: i.carat, grams: i.grams, rate: i.rate }], money: i.money, grams22: i.grams_22, is: "item",
});

const Purchases: React.FC<{ data: Shop; privacy: boolean }> = ({ data, privacy }) => {
  const [open, setOpen] = useState<string[]>([]);
  const { total } = data;
  const [first, others] = useFirst(data.purchases);
  const toggle = (key: string) => setOpen((now) => (now.includes(key) ? now.filter((k) => k !== key) : [...now, key]));
  const rows = first.map((p) => ({
    p, key: p.number, cells: columns({ weights: p.weights, money: p.money, grams22: p.grams_22 }, privacy),
    notes: [...saidOf(p, privacy), ...(p.note ? [maskQualityText(p.note, privacy)] : [])],
  }));
  const all = columns({ weights: total.weights, money: total.money, grams22: total.grams_22, is: "total" }, privacy);
  return (
    <>
      <div className="hidden overflow-x-auto lg:block" tabIndex={0} role="region" aria-label="Purchases, table">
        <table className="cv-ledger-table text-sm! [&_:is(td,th)]:px-1.5!" aria-label="Purchases">
          <thead>
            <tr>
              <th>Date</th>
              {all.map((c) => <th key={c.name} className="num whitespace-normal!">{c.name}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map(({ p, key, cells, notes }) => (
              <React.Fragment key={key}>
                <tr>
                  <td>
                    <span className="flex items-center gap-1 whitespace-nowrap">
                      <Opener of={p} open={open.includes(key)} onToggle={() => toggle(key)} />
                      {formatDayMonth(p.day)}
                    </span>
                  </td>
                  {cells.map((c) => <td key={c.name} className="num">{c.cell}</td>)}
                </tr>
                {open.includes(key) &&
                  p.items.map((i, n) => (
                    <tr key={n} className="bg-surface-sunken">
                      <td className="whitespace-normal!"><span className="block pl-8">{itemName(i)}</span></td>
                      {columns(itemRow(i), privacy).map((c) => <td key={c.name} className="num">{c.cell}</td>)}
                    </tr>
                  ))}
                {open.includes(key) &&
                  notes.map((note, n) => (
                    <tr key={`note ${n}`} className="bg-surface-sunken text-ink-muted">
                      <td colSpan={all.length + 1} className="whitespace-normal!"><span className="block pl-8">{note}</span></td>
                    </tr>
                  ))}
              </React.Fragment>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td>{count(data.purchases.length, "purchase")}</td>
              {all.map((c) => <td key={c.name} className="num">{c.cell}</td>)}
            </tr>
          </tfoot>
        </table>
      </div>
      <ul aria-label="Purchases" className="divide-y divide-rule lg:hidden">
        {rows.map(({ p, key, cells, notes }) => (
          <li key={key} className="space-y-1.5 py-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="flex min-w-0 items-center gap-1 font-semibold">
                <Opener of={p} open={open.includes(key)} onToggle={() => toggle(key)} />
                {formatDayMonth(p.day)}
              </span>
              <span className="tabular-nums">{cells.find((c) => c.name === "Total")?.cell}</span>
            </div>
            <dl className="grid grid-cols-2 gap-x-2 gap-y-1 text-sm sm:grid-cols-4">
              {cells.filter((c) => c.name !== "Total").map(({ name, cell }) => (
                <div key={name} className="min-w-0">
                  <dt className="text-xs text-ink-muted">{name}</dt>
                  <dd className="tabular-nums">{cell}</dd>
                </div>
              ))}
            </dl>
            {open.includes(key) && (
              <ul className="space-y-1 rounded-card bg-surface-sunken p-2 text-sm">
                {p.items.map((i, n) => (
                  <li key={n} className="flex justify-between gap-3">
                    <span>{itemName(i)}{i.grams !== null && <span className="text-ink-muted">, {i.grams} g, {purity(i)}</span>}</span>
                    <span className="tabular-nums"><Amount value={i.money.total} privacy={privacy} /></span>
                  </li>
                ))}
                {notes.map((note, n) => <li key={`note ${n}`} className="text-ink-muted">{note}</li>)}
              </ul>
            )}
          </li>
        ))}
        <li className="flex justify-between gap-2 py-2.5 font-semibold">
          <span>{count(data.purchases.length, "purchase")}</span>
          <Amount value={total.money.total} privacy={privacy} />
        </li>
      </ul>
      {others}
    </>
  );
};

/** "7 to 8 Aug 2025": a purchase is made within a week, so its first day rarely needs its month. */
const purchaseDays = (days: string[]) => {
  const [first, last] = [days[0], days[days.length - 1]];
  return first !== last && first.slice(0, 7) === last.slice(0, 7) ? `${Number(first.slice(8))} to ${formatDayMonth(last)}` : dayRange(first, last);
};

/** Paid less used: red when the bank doesn't show enough being paid in. */
const Difference: React.FC<{ value: string | null; privacy: boolean }> = ({ value, privacy }) => (
  <Money value={value} privacy={privacy} signed className={value !== null && Number(value) < 0 ? "text-loss!" : "text-ink!"} />
);

const noLine = "[&>td]:border-b-0!";
/** A line over the whole width, under a purchase or the totals: what made up the shortfall, and a note. */
const Under: React.FC<{ rest: Paid[]; note?: string; privacy: boolean }> = ({ rest, note, privacy }) => (
  <tr>
    <td colSpan={4} className="h-auto! border-t-0! pt-0! text-xs font-normal! whitespace-normal! text-ink-muted">
      {rest.length > 0 && <div>+ <Ways of={rest} privacy={privacy} /></div>}
      {note && <div>Not proven: {maskQualityText(note, privacy)}</div>}
    </td>
  </tr>
);

const SchemeRow: React.FC<{ use: Use; privacy: boolean }> = ({ use, privacy }) => (
  <>
    <tr className={use.note || use.rest.length > 0 ? noLine : undefined}>
      <td className="whitespace-normal!">{purchaseDays(use.days)}</td>
      <td className="num">
        <Money value={use.used} privacy={privacy} />
        {!isZero(use.paid_back) && (
          <div className="text-xs whitespace-normal text-ink-muted"><Money value={use.paid_back} privacy={privacy} /> of it paid back</div>
        )}
      </td>
      <td className="num">
        <Money value={use.paid} privacy={privacy} />
        {use.instalments > 0 && <div className="text-xs text-ink-muted">{count(use.instalments, "payment")}</div>}
      </td>
      <td className="num font-semibold"><Difference value={use.difference} privacy={privacy} /></td>
    </tr>
    {(use.note || use.rest.length > 0) && <Under rest={use.rest} note={use.note} privacy={privacy} />}
  </>
);

const Scheme: React.FC<{ data: Shop; privacy: boolean }> = ({ data, privacy }) => {
  const { scheme, scheme_total: total } = data;
  const [first, others] = useFirst(scheme);
  return (
    <div className="space-y-2">
      {scheme.some((u) => Number(u.difference ?? 0) < 0) && (
        <p className="text-sm text-ink-muted"><span className="text-loss">Red</span> is scheme money used that wasn&apos;t found in the bank.</p>
      )}
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Scheme payments, table">
        <table className="cv-ledger-table max-sm:text-sm! max-sm:[&_:is(td,th)]:px-0.5!" aria-label="Scheme payments">
          <thead>
            <tr>
              <th>Purchase</th>
              <th className="num whitespace-normal!">Scheme money used</th>
              <th className="num whitespace-normal!">Paid in</th>
              <th className="num">Difference</th>
            </tr>
          </thead>
          <tbody>
            {first.map((u) => <SchemeRow key={u.days[0]} use={u} privacy={privacy} />)}
          </tbody>
          <tfoot>
            <tr className={total.rest.length > 0 ? noLine : undefined}>
              <td>All</td>
              <td className="num"><Money value={total.used} privacy={privacy} /></td>
              <td className="num"><Money value={total.paid} privacy={privacy} /></td>
              <td className="num"><Difference value={total.difference} privacy={privacy} /></td>
            </tr>
            {total.rest.length > 0 && <Under rest={total.rest} privacy={privacy} />}
          </tfoot>
        </table>
      </div>
      {others}
      {!isZero(total.waiting) && (
        <p className="text-sm text-ink-muted"><Money value={total.waiting} privacy={privacy} /> more was paid in since, and isn&apos;t used yet.</p>
      )}
    </div>
  );
};

const Jeweller: React.FC<{ data: Shop; privacy: boolean }> = ({ data, privacy }) => {
  const [chosen, setView] = useRemembered("jewellery", VIEWS, "purchases");
  const view = data.scheme.length > 0 ? chosen : "purchases";
  const held = data.not_as_held;
  return (
    <Card as="section" aria-label={data.name} className="space-y-4 p-3 sm:p-4">
      <h2 className="text-lg font-semibold tracking-tight">{data.name}</h2>
      {held && (
        <Callout tone="warning" title={`“${held.holding}” doesn't match these invoices`}>
          They have {held.grams} g for <Money value={held.cost} privacy={privacy} />.{" "}
          {held.held_grams === null ? "There is no such holding, so net worth leaves this gold out." : (
            <>The holding, which net worth counts, has {held.held_grams} g for <Money value={held.held_cost} privacy={privacy} />.</>
          )}
        </Callout>
      )}
      {data.purchases.filter((p) => p.doubts.length > 0).map((p) => (
        <Callout key={p.number} tone="warning" title={`Invoice ${p.number} of ${formatDayMonth(p.day)} doesn't add up`}>
          {p.doubts.map((d) => <p key={d}>{privacy ? "Its figures are hidden." : d}</p>)}
        </Callout>
      ))}
      <Totals total={data.total} privacy={privacy} />
      <Returns of={data.returns} held={!held} privacy={privacy} />
      {data.scheme.length > 0 && (
        <SegmentedControl
          label="Show"
          size="sm"
          value={view}
          onValueChange={setView}
          items={[{ value: "purchases", label: "Purchases" }, { value: "scheme", label: "Scheme payments" }]}
        />
      )}
      {view === "purchases" ? <Purchases data={data} privacy={privacy} /> : <Scheme data={data} privacy={privacy} />}
    </Card>
  );
};

/**
 * A card for each jeweller with an invoice, above `children`. Most people have none, so `children`
 * wait for the answer: shown before it, they would jump down.
 */
export const Jewellery: React.FC<{ panId: string; refreshToken: unknown; privacy: boolean; children?: React.ReactNode }> = ({
  panId, refreshToken, privacy, children,
}) => {
  const { data, failed, retry } = useLoaded<Jewels>(`/api/jewellery?${new URLSearchParams(panId ? { pan_id: panId } : {})}`, refreshToken);
  const waiting = !data && !failed;
  return (
    <>
      {waiting && <p role="status" className="min-h-dvh text-sm text-ink-muted">Loading…</p>}
      {failed && <LoadError title="Jewellery couldn't be loaded" message={failed} onRetry={retry} />}
      {data?.shops.map((s) => <Jeweller key={s.name} data={s} privacy={privacy} />)}
      <div hidden={waiting}>{children}</div>
    </>
  );
};
