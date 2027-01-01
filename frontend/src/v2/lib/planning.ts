/** `PLANNING.md` as the Financial planning page shows it. What doesn't fit the layout is kept as plain blocks. */
import { maskInrText } from "../../lib/privacy";
import { readMarkdown, ticked, type Block } from "./plainMarkdown";

/** `needs` is "Needs <a name>": the question waits for that person. `other` is any status we don't know. */
export type StatusKind = "answered" | "partly" | "needs" | "ca" | "adviser" | "other";

export interface Question {
  title: string;
  /** Null when the question has no `Status:` line first. */
  status: { kind: StatusKind; text: string } | null;
  short: string | null;
  details: Block[];
  next: string | null;
}

export interface Category {
  /** Null for questions written before the first category. */
  name: string | null;
  /** What is written under the category's name, before its first question. */
  notes: Block[];
  questions: Question[];
}

export interface Step {
  done: boolean;
  what: string;
  who: string;
  by: string;
  why: string;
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

const labelled = (block: Block | undefined, label: string) =>
  block?.kind === "text" ? (new RegExp(`^${label}:\\s*(.+)$`, "i").exec(block.text)?.[1] ?? null) : null;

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

function question(title: string, blocks: Block[]): Question {
  const written = labelled(blocks[0], "Status");
  const afterStatus = written === null ? blocks : blocks.slice(1);
  const next = labelled(afterStatus[afterStatus.length - 1], "Next");
  const { short, rest } = shortAnswer(next === null ? afterStatus : afterStatus.slice(0, -1));
  return { title, status: written === null ? null : statusOf(written), short, details: rest, next };
}

function stepsOf(blocks: Block[]): Pick<Plan, "steps" | "stepNotes"> {
  const steps: Step[] = [];
  const stepNotes: Block[] = [];
  for (const block of blocks) {
    if (block.kind === "list") {
      for (const item of block.items) {
        const last = steps[steps.length - 1];
        if (item.nested && last) last.more.push(item.text);
        else steps.push({ done: item.done === true, what: item.text, who: "", by: "", why: "", more: [] });
      }
      continue;
    }
    const column = (name: string) => (block.kind === "table" ? block.head.findIndex((h) => h.toLowerCase() === name) : -1);
    const [what, who, by, why] = ["do", "who", "by", "why"].map(column);
    if (block.kind !== "table" || what < 0) {
      stepNotes.push(block);
      continue;
    }
    for (const row of block.rows) {
      const cell = (at: number) => (at < 0 ? "" : (row.cells[at] ?? ""));
      const task = ticked(cell(what));
      const more = row.cells.flatMap((text, at) => {
        const known = [what, who, by, why].includes(at) || (at === 0 && ticked(text).text === "");
        return known || !text ? [] : [block.head[at] ? `${block.head[at]}: ${text}` : text];
      });
      steps.push({
        done: (task.done ?? row.done) === true, what: task.text, who: cell(who), by: cell(by), why: cell(why), more,
      });
    }
  }
  return { steps, stepNotes };
}

export function readPlan(source: string): Plan {
  const plan: Plan = { title: null, updated: null, intro: [], steps: [], stepNotes: [], categories: [] };
  const recommended: Block[] = [];
  const open: { category: Category | null; asked: { title: string; blocks: Block[] } | null } = {
    category: null, asked: null,
  };
  let into: Block[] = plan.intro;
  const closeQuestion = () => {
    if (open.asked && open.category) open.category.questions.push(question(open.asked.title, open.asked.blocks));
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
  return { ...plan, ...stepsOf(recommended) };
}

/** Amounts in the file, hidden as privacy mode hides them elsewhere. "Rs 5,000", "INR 5,000" and "5 lakh" are amounts here too. */
export const maskPlanText = (text: string) =>
  maskInrText(text)
    .replace(/\b(Rs\.?|INR)\s*[\d,]+(?:\.\d+)?(?:\s*(?:Cr|L|K)\b)?/gi, "$1 ••••")
    .replace(/\b\d[\d,]*(?:\.\d+)?(\s*(?:lakhs?|lacs?|crores?)\b)/gi, "••••$1");
