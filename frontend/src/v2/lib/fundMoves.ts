import type { components } from "../../api/schema";
import { formatDayMonth } from "../../lib/istDate";

export type Moves = components["schemas"]["FundMovesResponse"];
export type Group = components["schemas"]["MoveGroupDto"];
export type Fund = components["schemas"]["MoveFundDto"];
export type Part = components["schemas"]["MovePartDto"];
export type Step = components["schemas"]["StepDto"];

/** What the money of a fund does, in the order its band is stacked. */
export type State = "this_year" | "next_year" | "waits" | "open" | "stays";
export const STATES: readonly State[] = ["this_year", "next_year", "waits", "open", "stays"];

/** Always with the year: these dates run over three of them. */
export const day = (iso: string) => formatDayMonth(iso, new Date(0));

/** "Axis Large Cap Fund - Direct Plan - Growth" as "Axis Large Cap Fund". */
export function shortFund(name: string): string {
  return name.replace(/\s*[-–(]\s*(?:direct|regular)\b.*$/i, "").replace(/\s+/g, " ").trim() || name;
}

export const stateWords = (moves: Pick<Moves, "year_end" | "next_year_start">): Record<State, string> => ({
  this_year: `Free now: by ${day(moves.year_end)}`,
  next_year: `Free now: from ${day(moves.next_year_start)}`,
  waits: "Waits: locked, or under a year old",
  open: "Free now: until you choose",
  stays: "Stays",
});

export interface Segment {
  state: State;
  value: number;
}

/** A fund's money in view by what it does. Empty when nothing of it has a value. */
export function segments(fund: Fund): Segment[] {
  const sums = new Map<State, number>();
  const add = (state: State, value: number) => value > 0 && sums.set(state, (sums.get(state) ?? 0) + value);
  for (const part of fund.parts) {
    const waits = part.waits.reduce((sum, w) => sum + Number(w.value), 0);
    if (part.when === "stays") {
      add("stays", Number(part.value ?? 0));
      continue;
    }
    add("waits", waits);
    // Without a figure for the free units, what is left of the value is drawn as waiting.
    if (part.free_value === null) add("waits", Number(part.value ?? 0) - waits);
    else add(part.when ?? "open", Number(part.free_value));
  }
  return STATES.flatMap((state) => (sums.has(state) ? [{ state, value: sums.get(state)! }] : []));
}

export interface Box {
  top: number;
  height: number;
}

export interface Band {
  key: string;
  state: State;
  d: string;
}

/** As thick as the money: `perRupee` pixels for each rupee, and never too thin to see. */
export const thickness = (value: number, perRupee: number) => Math.max(2, value * perRupee);

/**
 * The bands of one group, in a drawing `width` wide. Each leaves the middle of its fund's box and
 * they arrive one under the other in the middle of the box they go to.
 */
export function bands(
  sources: Array<{ id: number; box: Box; parts: Array<{ state: State; size: number }> }>,
  target: Box,
  width: number
): Band[] {
  const total = sources.reduce((sum, s) => sum + s.parts.reduce((a, p) => a + p.size, 0), 0);
  let to = target.top + target.height / 2 - total / 2;
  const found: Band[] = [];
  for (const source of sources) {
    const own = source.parts.reduce((a, p) => a + p.size, 0);
    let from = source.box.top + source.box.height / 2 - own / 2;
    for (const part of source.parts) {
      const mid = width / 2;
      const [a, b, c, d] = [from, from + part.size, to + part.size, to].map((n) => Math.round(n * 10) / 10);
      found.push({
        key: `${source.id}:${part.state}`,
        state: part.state,
        d: `M0 ${a}C${mid} ${a} ${mid} ${d} ${width} ${d}V${c}C${mid} ${c} ${mid} ${b} 0 ${b}Z`,
      });
      from += part.size;
      to += part.size;
    }
  }
  return found;
}

export interface Line {
  state: State | "missing";
  text: string;
  /** Shown before the text when the person's units aren't all in one line. */
  value: string | null;
}

const range = (first: string, last: string) => (first === last ? day(first) : `${day(first)} to ${day(last)}`);

/** The tax of one person's sales in one year. */
export interface YearTax {
  /** On the gains. Null when it isn't known. */
  tax: string | null;
  /** More income tax as the rebate goes. Null unless the person gave their income. */
  rebate: string | null;
  /** Whether the person said anything of their other income. */
  checked: boolean;
}

/** ", tax-free" and the like, for a sale whose year has this tax. */
function taxed(of: YearTax | undefined): string {
  if (!of) return "";
  if (of.tax === null) return ", tax —";
  if (Number(of.tax) + Number(of.rebate ?? 0) > 0) return ", with tax";
  return of.checked ? ", tax-free" : ", no gains tax";
}

/** What one person's units of a fund do, in words. `taxOf` has nothing for a year without sales of theirs. */
export function partLines(part: Part, moves: Pick<Moves, "year_end" | "next_year_start">, taxOf: (when: string) => YearTax | undefined): Line[] {
  if (part.when === "stays") return [{ state: "stays", text: "Stays", value: null }];
  const lines: Line[] = [];
  const free = Number(part.free_value ?? 0);
  if (part.missing) lines.push({ state: "missing", text: `— ${part.missing}`, value: null });
  if (free > 0) {
    const tax = part.when ? taxed(taxOf(part.when)) : "";
    const text =
      part.when === "this_year"
        ? `Free now${tax} before ${day(moves.year_end)}`
        : part.when === "next_year"
          ? `Free now${tax} from ${day(moves.next_year_start)}`
          : "Free now";
    lines.push({ state: part.when ?? "open", text, value: part.free_value });
  }
  for (const wait of part.waits) {
    lines.push({
      state: "waits",
      text: wait.reason === "lock" ? `Free on ${range(wait.first, wait.last)}` : `Under a year old until ${range(wait.first, wait.last)}`,
      value: wait.value,
    });
  }
  return lines.length > 1 ? lines : lines.map((line) => ({ ...line, value: null }));
}

/** The tax of each person's sales in each year, for `partLines`. */
export function taxByPerson(steps: Step[]): (panId: string, when: string) => YearTax | undefined {
  const found = new Map<string, YearTax>();
  for (const step of steps) {
    for (const person of step.people) {
      found.set(`${person.pan_id}:${step.when}`, { tax: person.tax, rebate: person.rebate_tax, checked: person.income !== "unknown" });
    }
  }
  return (panId, when) => found.get(`${panId}:${when}`);
}
