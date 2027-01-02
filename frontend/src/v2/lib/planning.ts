/** `PLANNING.md` as To do and Answers show it. What doesn't fit the layout is kept as plain blocks. */
import { maskInrText } from "../../lib/privacy";
import { bucketLabel, FUNDS_BUCKET } from "./buckets";
import { readMarkdown, ticked, type Block } from "./plainMarkdown";

/** `needs` is "Needs <a name>": the question waits for that person. `other` is any status we don't know. */
export type StatusKind = "answered" | "partly" | "needs" | "ca" | "adviser" | "other";

export type Level = "must" | "should" | "could";

export interface Question {
  /** What its saved state in To do goes by: made from its title. */
  key: string;
  /** The key of the step that settles it, from its own `Key:` line. */
  step: string | null;
  title: string;
  /** Null when the question has no `Status:` line first. */
  status: { kind: StatusKind; text: string } | null;
  short: string | null;
  details: Block[];
  next: string | null;
  /** Where else it shows: a page's name in the address, or an asset filter of Holdings. Its own `Page:` line, else its category's. */
  places: string[];
  /** Names on its `Page:` line that are no page of ours. */
  unknownPlaces: string[];
}

export interface Category {
  /** Null for questions written before the first category. */
  name: string | null;
  /** What is written under the category's name, before its first question. */
  notes: Block[];
  questions: Question[];
}

export interface Step {
  /** What its saved state goes by: the `Key` column, else made from what is to do. Never shown. */
  key: string;
  /** The `Level` column: Must, Should or Could. Should without one. */
  level: Level;
  done: boolean;
  what: string;
  who: string;
  by: string;
  /** `by` when it is a real day written as 2027-03-15, else null. */
  due: string | null;
  why: string;
  /** From the `Page` column, as for a question. */
  places: string[];
  /** Columns and sub-points we have no place for, as "Column: text". */
  more: string[];
}

export interface Plan {
  title: string | null;
  updated: string | null;
  intro: Block[];
  steps: Step[];
  /** What is under Recommendations and is neither a list nor a table with a "Do" column. */
  stepNotes: Block[];
  categories: Category[];
}

const OWN_PAGES: Record<string, string> = {
  tax: "Tax", loans: "Loans", bank: "Bank", recurring: "Recurring", insurance: "Insurance", cards: "Credit cards",
  overview: "Summary",
};
const RETIREMENT = ["epf", "ppf", "nps"];
/** What a `Page:` line may say, in small letters, and where that is. Holdings' Gold and Silver show what Metals does. */
const PLACES: Record<string, string[]> = {
  tax: ["tax"], loans: ["loans"], bank: ["bank"], recurring: ["recurring"], insurance: ["insurance"],
  cards: ["cards"], "credit cards": ["cards"],
  summary: ["overview"],
  "mutual funds": [FUNDS_BUCKET], "mutual fund": [FUNDS_BUCKET], mfs: [FUNDS_BUCKET],
  "us stocks": ["us_stocks"],
  "india stocks": ["india_stocks"],
  metals: ["metals"], pms: ["pms"], cash: ["cash"], property: ["property"],
  fixed: ["fixed"], deposits: ["fixed"], "fixed deposits": ["fixed"],
  retirement: RETIREMENT, epf: ["epf"], ppf: ["ppf"], nps: ["nps"],
};

/** The name and address of a place a question or step belongs to. */
export const placeLink = (place: string) =>
  place in OWN_PAGES
    ? { label: OWN_PAGES[place], href: `#${place}` }
    : { label: bucketLabel(place), href: `#holdings?bucket=${place}` };

function placesNamed(written: string) {
  const places: string[] = [];
  const unknown: string[] = [];
  for (const name of written.split(",").map((part) => part.trim()).filter(Boolean)) {
    const known = PLACES[name.toLowerCase().replace(/\s+/g, " ")];
    if (known) places.push(...known.filter((place) => !places.includes(place)));
    else unknown.push(name);
  }
  return { places, unknown };
}

/** The `Page:` lines among the first `within` blocks, and the blocks without them. `places` is null when there is no such line. */
function pageLines(blocks: Block[], within = blocks.length) {
  const written = blocks.slice(0, within).flatMap((block) => labelled(block, "Page") ?? []);
  return {
    ...(written.length ? placesNamed(written.join(",")) : { places: null, unknown: [] }),
    rest: blocks.filter((block, at) => at >= within || labelled(block, "Page") === null),
  };
}

const DAY = /^(\d{4})-(\d{2})-(\d{2})$/;
const dayNumber = (day: string) => {
  const [, y, m, d] = DAY.exec(day) ?? [];
  const at = new Date(Date.UTC(Number(y), Number(m) - 1, Number(d)));
  // 2027-02-30 is no day.
  return at.getUTCDate() === Number(d) && at.getUTCMonth() === Number(m) - 1 ? at.getTime() / 86_400_000 : null;
};

/** Days from `today` to `due`, both as 2027-03-15: under 0 once it is overdue. Today comes from the server, in India's time. */
export const daysLeft = (due: string, today: string) => (dayNumber(due) ?? 0) - (dayNumber(today) ?? 0);

/** A short name of small letters and digits for some text, to save a state under. Masked PANs and amounts leave nothing. */
export const keyFrom = (text: string) =>
  text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80).replace(/-+$/, "") || "unnamed";

/** The same key a second time gets "-2", so that two rows never share a state. */
function apart<T extends { key: string }>(things: T[]): T[] {
  const seen = new Map<string, number>();
  for (const thing of things) {
    const times = (seen.get(thing.key) ?? 0) + 1;
    seen.set(thing.key, times);
    if (times > 1) thing.key = `${thing.key}-${times}`;
  }
  return things;
}

const LEVELS: readonly Level[] = ["must", "should", "could"];
const levelOf = (written: string): Level => LEVELS.find((level) => level === written.trim().toLowerCase()) ?? "should";

const STATUSES: [RegExp, StatusKind][] = [
  [/^answered$/i, "answered"],
  [/^partly answered$/i, "partly"],
  [/^needs\s+\S/i, "needs"],
  [/^for (the |a )?CA$/i, "ca"],
  [/^for (the |an? )?advis[eo]r$/i, "adviser"],
];

const statusOf = (written: string) => {
  const text = written.replace(/\.$/, "");
  return { kind: STATUSES.find(([shape]) => shape.test(text))?.[1] ?? ("other" as const), text };
};

function labelled(block: Block | undefined, label: string) {
  return block?.kind === "text" ? (new RegExp(`^${label}:\\s*(.+)$`, "i").exec(block.text)?.[1] ?? null) : null;
}

/** A short answer in bold may run over several lines of the file. */
function shortAnswer(blocks: Block[]): { short: string | null; rest: Block[] } {
  const first = blocks[0];
  if (first?.kind !== "text" || labelled(first, "Next") !== null) return { short: null, rest: blocks };
  if (!first.text.startsWith("**")) return { short: first.text, rest: blocks.slice(1) };
  let text = "";
  for (let used = 0; used < blocks.length; used++) {
    const line = blocks[used];
    if (line.kind !== "text") break;
    text = text ? `${text} ${line.text}` : line.text;
    if (text.length > 4 && text.endsWith("**")) {
      const inner = text.slice(2, -2);
      // "**One.** Two **three.**" is a sentence with bold words, not one bold answer.
      return { short: inner.includes("**") ? text : inner, rest: blocks.slice(used + 1) };
    }
  }
  return { short: first.text, rest: blocks.slice(1) };
}

function question(title: string, all: Block[], inherited: string[]): Question {
  // `Page:` and `Key:` are next to `Status:`, before or after it.
  const named = all.slice(0, 3).find((block) => labelled(block, "Key") !== null);
  const { places, unknown, rest: blocks } = pageLines(named ? all.filter((block) => block !== named) : all, 2);
  const written = labelled(blocks[0], "Status");
  const afterStatus = written === null ? blocks : blocks.slice(1);
  const next = labelled(afterStatus[afterStatus.length - 1], "Next");
  const { short, rest } = shortAnswer(next === null ? afterStatus : afterStatus.slice(0, -1));
  return {
    key: `q:${keyFrom(title)}`, step: named ? `step:${keyFrom(labelled(named, "Key") ?? "")}` : null, title, status: written === null ? null : statusOf(written), short, details: rest, next,
    places: places ?? inherited, unknownPlaces: unknown,
  };
}

function stepsOf(blocks: Block[]): Pick<Plan, "steps" | "stepNotes"> {
  const steps: Step[] = [];
  const stepNotes: Block[] = [];
  for (const block of blocks) {
    if (block.kind === "list") {
      for (const item of block.items) {
        const last = steps[steps.length - 1];
        if (item.nested && last) last.more.push(item.text);
        else steps.push({ key: `step:${keyFrom(item.text)}`, level: "should", done: item.done === true, what: item.text, who: "", by: "", due: null, why: "", places: [], more: [] });
      }
      continue;
    }
    const column = (name: string) => (block.kind === "table" ? block.head.findIndex((h) => h.toLowerCase() === name) : -1);
    const [what, who, by, why, page, key, level] = ["do", "who", "by", "why", "page", "key", "level"].map(column);
    if (block.kind !== "table" || what < 0) {
      stepNotes.push(block);
      continue;
    }
    for (const row of block.rows) {
      const cell = (at: number) => (at < 0 ? "" : (row.cells[at] ?? ""));
      const task = ticked(cell(what));
      const { places, unknown } = placesNamed(cell(page));
      const more = row.cells.flatMap((text, at) => {
        const known = [what, who, by, why, page, key, level].includes(at) || (at === 0 && ticked(text).text === "");
        return known || !text ? [] : [block.head[at] ? `${block.head[at]}: ${text}` : text];
      });
      if (unknown.length) more.push(`Page: ${unknown.join(", ")}`);
      steps.push({
        key: `step:${keyFrom(ticked(cell(key)).text || task.text)}`, level: levelOf(cell(level)),
        done: (task.done ?? row.done) === true, what: task.text, who: cell(who), by: cell(by),
        due: dayNumber(cell(by)) === null ? null : cell(by), why: cell(why), places, more,
      });
    }
  }
  return { steps: apart(steps), stepNotes };
}

export function readPlan(source: string): Plan {
  const plan: Plan = { title: null, updated: null, intro: [], steps: [], stepNotes: [], categories: [] };
  const recommended: Block[] = [];
  const open: { category: Category | null; asked: { title: string; blocks: Block[] } | null } = {
    category: null, asked: null,
  };
  let into: Block[] = plan.intro;
  const closeQuestion = () => {
    if (open.asked && open.category) {
      const inherited = pageLines(open.category.notes).places ?? [];
      open.category.questions.push(question(open.asked.title, open.asked.blocks, inherited));
    }
    open.asked = null;
  };
  const startCategory = (name: string | null) => {
    open.category = { name, notes: [], questions: [] };
    plan.categories.push(open.category);
    return open.category.notes;
  };
  readMarkdown(source).forEach((block, at) => {
    const level = block.kind === "heading" ? block.level : 0;
    if (level === 1 && at === 0 && block.kind === "heading") plan.title = block.text;
    else if (level === 2 && block.kind === "heading") {
      closeQuestion();
      into = /^recommendations$/i.test(block.text) ? recommended : startCategory(block.text);
    } else if (level === 3 && block.kind === "heading" && into !== recommended) {
      closeQuestion();
      if (!open.category) startCategory(null);
      open.asked = { title: block.text, blocks: [] };
      into = open.asked.blocks;
    } else if (into === plan.intro && plan.updated === null && labelled(block, "Updated") !== null) {
      plan.updated = labelled(block, "Updated");
    } else into.push(block);
  });
  closeQuestion();
  for (const category of plan.categories) {
    const { unknown, rest } = pageLines(category.notes);
    category.notes = unknown.length ? [{ kind: "text", text: `Page: ${unknown.join(", ")}` }, ...rest] : rest;
  }
  apart(plan.categories.flatMap((category) => category.questions));
  return { ...plan, ...stepsOf(recommended) };
}

/** Steps still to do, the earliest day first and those without a day last. */
export const openSteps = (steps: Step[]) =>
  steps.filter((step) => !step.done).sort((a, b) => (a.due ?? "9") < (b.due ?? "9") ? -1 : (a.due ?? "9") > (b.due ?? "9") ? 1 : 0);

/** The part of the plan that one page or asset filter shows. */
export const partFor = (plan: Plan, place: string) => ({
  steps: openSteps(plan.steps.filter((step) => step.places.includes(place))),
  // Those about this place first, then those that only touch it.
  questions: plan.categories.flatMap((category) => category.questions).filter((asked) => asked.places.includes(place))
    .sort((a, b) => Number(b.places[0] === place) - Number(a.places[0] === place)),
});

/**
 * The file with its amounts hidden. The keys are those of the file as written, so that a saved state
 * stays with its row whether or not amounts are hidden.
 */
export function readPlanMasked(source: string): Plan {
  const plan = readPlan(maskPlanText(source));
  const written = readPlan(source);
  plan.steps.forEach((step, at) => (step.key = written.steps[at]?.key ?? step.key));
  const asked = written.categories.flatMap((category) => category.questions);
  plan.categories.flatMap((category) => category.questions).forEach((q, at) => (q.key = asked[at]?.key ?? q.key));
  return plan;
}

/** Amounts in the file, hidden as privacy mode hides them elsewhere. "Rs 5,000", "INR 5,000" and "5 lakh" are amounts here too. */
export const maskPlanText = (text: string) =>
  maskInrText(text)
    .replace(/\b(Rs\.?|INR)\s*[\d,]+(?:\.\d+)?(?:\s*(?:Cr|L|K)\b)?/gi, "$1 ••••")
    .replace(/\b\d[\d,]*(?:\.\d+)?(\s*(?:lakhs?|lacs?|crores?)\b)/gi, "••••$1");
