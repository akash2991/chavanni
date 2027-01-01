import React, { useState } from "react";
import type { components } from "../../api/schema";
import { Money } from "../../components/money/Money";
import { Callout, Card, IconButton, SegmentedControl } from "../../components/ui";
import { ChevronDown, ChevronRight } from "../../components/ui/icons";
import { formatDayMonth } from "../../lib/istDate";
import { chartSwatches } from "../../lib/overview";
import { maskQualityText } from "../../lib/quality";
import { useLoaded } from "../hooks/useLoaded";
import { useRemembered } from "../hooks/useRemembered";
import { count, dayRange } from "./bank/bankText";
import { Figure } from "./FigureCard";
import { LoadError } from "./LoadError";
import { ShortMoney } from "./money/ShortMoney";

type Jewels = components["schemas"]["JewelleryResponse"];
type Purchase = Jewels["purchases"][number];
type Item = Purchase["items"][number];
type Parts = Purchase["money"];
type Weight = Purchase["weights"][number];
type Use = Jewels["scheme"][number];

const NAME = "Jewellery bought";
const VIEWS = ["purchases", "scheme"] as const;

/** What the money went to. Each keeps its colour in the figures and the bar. */
const PARTS = [
  { id: "gold", name: "Gold" },
  { id: "diamonds", name: "Diamonds" },
  { id: "other_stones", name: "Other stones" },
  { id: "making", name: "Making charges" },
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

const Tile: React.FC<{ name: string; part?: PartId; figure: React.ReactNode; children?: React.ReactNode }> = ({
  name, part, figure, children,
}) => (
  <div role="group" aria-label={name} className="min-w-0">
    <div className="flex items-center gap-1.5 text-sm text-ink-muted">
      {part && <Dot of={part} />}
      {name}
    </div>
    <Figure>{figure}</Figure>
    {children && <p className="text-xs text-ink-muted">{children}</p>}
  </div>
);

const Totals: React.FC<{ total: Jewels["total"]; privacy: boolean }> = ({ total, privacy }) => {
  const { money } = total;
  const shown = PARTS.filter((p) => !isZero(money[p.id]));
  const swapped = [
    !isZero(total.old_gold) && { how: "old gold", amount: total.old_gold },
    !isZero(total.vouchers) && { how: "vouchers", amount: total.vouchers },
  ].filter((x) => x !== false);
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-x-4 gap-y-3 md:grid-cols-4">
        <Tile name="Total paid" figure={<ShortMoney reach value={money.total} privacy={privacy} />}>
          {swapped.length > 0 && (
            <>
              with{" "}
              {swapped.map(({ how, amount }, i) => (
                <React.Fragment key={how}>
                  {i > 0 && " and "}
                  <ShortMoney value={amount} privacy={privacy} /> in {how}
                </React.Fragment>
              ))}
            </>
          )}
        </Tile>
        <Tile name="Gold" part="gold" figure={<ShortMoney reach value={money.gold} privacy={privacy} />} />
        <Tile name="Diamonds" part="diamonds" figure={<ShortMoney reach value={money.diamonds} privacy={privacy} />}>
          {!isZero(total.diamond_carats) && `${total.diamond_carats} carat`}
        </Tile>
        <Tile name="Weight in 22 carat" figure={`${total.grams_22} g`}>
          {!isZero(total.grams_unknown) && `and ${Number(total.grams_unknown)} g of unknown purity`}
        </Tile>
      </div>
      <div className="space-y-1.5">
        <div aria-hidden className="flex h-3 gap-px overflow-hidden rounded-full">
          {shown.map((p) => (
            <div key={p.id} className={swatch(p.id)} style={{ flex: `${Math.max(0, Number(money[p.id]))} 0 0` }} />
          ))}
        </div>
        <ul aria-label="The rest of what was paid" className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {shown.filter((p) => p.id !== "gold" && p.id !== "diamonds").map((p) => (
            <li key={p.id} className="flex items-center gap-1.5">
              <Dot of={p.id} />
              <span className="text-ink-muted">{p.name}</span> <ShortMoney value={money[p.id]} privacy={privacy} />
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
};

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

const Purchases: React.FC<{ data: Jewels; privacy: boolean }> = ({ data, privacy }) => {
  const [open, setOpen] = useState<string[]>([]);
  const { total } = data;
  const shops = new Set(data.purchases.map((p) => p.shop)).size > 1;
  const toggle = (key: string) => setOpen((now) => (now.includes(key) ? now.filter((k) => k !== key) : [...now, key]));
  const rows = data.purchases.map((p) => ({
    p, key: `${p.shop} ${p.number}`, cells: columns({ weights: p.weights, money: p.money, grams22: p.grams_22 }, privacy),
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
            {rows.map(({ p, key, cells }) => (
              <React.Fragment key={key}>
                <tr>
                  <td>
                    <span className="flex items-center gap-1 whitespace-nowrap">
                      <Opener of={p} open={open.includes(key)} onToggle={() => toggle(key)} />
                      {formatDayMonth(p.day)}
                    </span>
                    {shops && <div className="pl-8 text-xs text-ink-muted">{p.shop}</div>}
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
                {open.includes(key) && p.note && (
                  <tr className="bg-surface-sunken text-ink-muted">
                    <td colSpan={all.length + 1} className="whitespace-normal!"><span className="block pl-8">{maskQualityText(p.note, privacy)}</span></td>
                  </tr>
                )}
              </React.Fragment>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td>{count(rows.length, "purchase")}</td>
              {all.map((c) => <td key={c.name} className="num">{c.cell}</td>)}
            </tr>
          </tfoot>
        </table>
      </div>
      <ul aria-label="Purchases" className="divide-y divide-rule lg:hidden">
        {rows.map(({ p, key, cells }) => (
          <li key={key} className="space-y-1.5 py-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="flex min-w-0 items-center gap-1 font-semibold">
                <Opener of={p} open={open.includes(key)} onToggle={() => toggle(key)} />
                {formatDayMonth(p.day)}
              </span>
              <span className="tabular-nums">{cells.find((c) => c.name === "Total")?.cell}</span>
            </div>
            {shops && <p className="text-sm text-ink-muted">{p.shop}</p>}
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
                {p.note && <li className="text-ink-muted">{maskQualityText(p.note, privacy)}</li>}
              </ul>
            )}
          </li>
        ))}
      </ul>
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

const SchemeRow: React.FC<{ use: Use; shops: boolean; privacy: boolean }> = ({ use, shops, privacy }) => (
  <>
    <tr className={use.note ? "[&>td]:border-b-0!" : undefined}>
      <td className="whitespace-normal!">
        {purchaseDays(use.days)}
        {shops && <div className="text-xs text-ink-muted">{use.shop}</div>}
      </td>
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
    {use.note && (
      <tr>
        <td colSpan={4} className="h-auto! pt-0! text-xs whitespace-normal! text-ink-muted">Not proven: {maskQualityText(use.note, privacy)}</td>
      </tr>
    )}
  </>
);

const Scheme: React.FC<{ data: Jewels; privacy: boolean }> = ({ data, privacy }) => {
  const { scheme, scheme_total: total } = data;
  const shops = new Set(scheme.map((u) => u.shop)).size > 1;
  return (
    <div className="space-y-2">
      {scheme.some((u) => Number(u.difference ?? 0) < 0) && (
        <p className="text-sm text-ink-muted"><span className="text-loss">Red</span> is scheme money on the invoices that wasn&apos;t found in the bank.</p>
      )}
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Scheme payments, table">
        <table className="cv-ledger-table max-sm:text-sm! max-sm:[&_:is(td,th)]:px-0.5!" aria-label="Scheme payments">
          <thead>
            <tr>
              <th>Purchase</th>
              <th className="num whitespace-normal!">Scheme money used</th>
              <th className="num whitespace-normal!">Paid from bank</th>
              <th className="num">Difference</th>
            </tr>
          </thead>
          <tbody>
            {scheme.map((u) => <SchemeRow key={`${u.shop} ${u.days[0]}`} use={u} shops={shops} privacy={privacy} />)}
          </tbody>
          <tfoot>
            <tr>
              <td>All</td>
              <td className="num"><Money value={total.used} privacy={privacy} /></td>
              <td className="num"><Money value={total.paid} privacy={privacy} /></td>
              <td className="num"><Difference value={total.difference} privacy={privacy} /></td>
            </tr>
          </tfoot>
        </table>
      </div>
      {!isZero(total.waiting) && (
        <p className="text-sm text-ink-muted"><Money value={total.waiting} privacy={privacy} /> more was paid in since, and isn&apos;t used yet.</p>
      )}
    </div>
  );
};

/** Jewellery invoices, and the monthly scheme that paid for them. Nothing without an invoice. */
export const Jewellery: React.FC<{ panId: string; refreshToken: unknown; privacy: boolean }> = ({ panId, refreshToken, privacy }) => {
  const [chosen, setView] = useRemembered("jewellery", VIEWS, "purchases");
  const { data, failed, retry } = useLoaded<Jewels>(`/api/jewellery?${new URLSearchParams(panId ? { pan_id: panId } : {})}`, refreshToken);
  if (failed) return <LoadError title={`${NAME} couldn't be loaded`} message={failed} onRetry={retry} />;
  if (!data || data.purchases.length === 0) return null;
  const view = data.scheme.length > 0 ? chosen : "purchases";
  return (
    <Card as="section" aria-label={NAME} className="space-y-4 p-3 sm:p-4">
      <h2 className="text-lg font-semibold tracking-tight">{NAME}</h2>
      {data.not_as_held.map((h) => (
        <Callout key={h.holding} tone="warning" title={`“${h.holding}” doesn't match these invoices`}>
          They have {h.grams} g for <Money value={h.gold} privacy={privacy} />.{" "}
          {h.held_grams === null ? "There is no such holding, so net worth leaves this gold out." : (
            <>The holding, which net worth counts, has {h.held_grams} g for <Money value={h.held_cost} privacy={privacy} />.</>
          )}
        </Callout>
      ))}
      {data.purchases.filter((p) => p.doubts.length > 0).map((p) => (
        <Callout key={`${p.shop} ${p.number}`} tone="warning" title={`Invoice ${p.number} of ${formatDayMonth(p.day)} doesn't add up`}>
          {p.doubts.map((d) => <p key={d}>{privacy ? "Its figures are hidden." : d}</p>)}
        </Callout>
      ))}
      <Totals total={data.total} privacy={privacy} />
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
