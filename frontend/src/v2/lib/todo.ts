/** The To do list: the plan's steps and the questions that wait for an answer, in the order to act on them. */
import { daysLeft, type Level, type Plan, type Question } from "./planning";

/** What was said about one row. `later` hides it until `until`; the server gives it back as `open` from that day. */
export interface Saved {
  state: "open" | "done" | "not_needed" | "later";
  until: string | null;
  pinned: boolean;
}

export type SavedByKey = Readonly<Record<string, Saved>>;

export const UNTOUCHED: Saved = { state: "open", until: null, pinned: false };

export interface TodoItem {
  key: string;
  what: string;
  /** As written: "Asha and Ravi". */
  who: string;
  /** Each person in `who`. */
  people: string[];
  /** A real day as 2027-03-15, else null. */
  due: string | null;
  /** The `By` column as written, when it is no day: "before the return". */
  by: string;
  level: Level;
  why: string;
  more: string[];
  places: string[];
  /** Set for a question that waits for an answer. */
  question: Question | null;
  /** Ticked in the file itself. */
  doneInFile: boolean;
}

export type GroupName = "pinned" | "now" | "month" | "later" | "none";

export const GROUP_LABELS: Record<GroupName, string> = {
  pinned: "Pinned", now: "Now", month: "This month", later: "Later", none: "No date",
};

const GROUPS: readonly GroupName[] = ["pinned", "now", "month", "later", "none"];
const RANK: Record<Level, number> = { must: 0, should: 1, could: 2 };
export const NOW_DAYS = 7;
export const MONTH_DAYS = 31;

/** "Asha, Ravi & the CA" and "Asha and Ravi" are three and two people. */
export const peopleOf = (who: string) =>
  who.split(/\s*(?:,|&|\/|\band\b)\s*/i).map((name) => name.trim()).filter(Boolean);

/** Every step of the plan, and every question whose status is "Needs <a name>", unless a step in the list settles it. */
export function itemsOf(plan: Plan): TodoItem[] {
  const steps = plan.steps.map((step): TodoItem => ({
    key: step.key, what: step.what, who: step.who, people: peopleOf(step.who), due: step.due,
    by: step.due === null ? step.by : "", level: step.level, why: step.why, more: step.more, places: step.places,
    question: null, doneInFile: step.done,
  }));
  const listed = new Set(steps.map((step) => step.key));
  const asked = plan.categories.flatMap((category) => category.questions)
    .filter((q) => q.status?.kind === "needs" && !(q.step && listed.has(q.step)))
    .map((q): TodoItem => {
      const who = q.status!.text.replace(/^needs\s+/i, "");
      return {
        key: q.key, what: q.title, who, people: peopleOf(who), due: null, by: "", level: "should", why: "", more: [],
        places: q.places, question: q, doneInFile: false,
      };
    });
  return [...steps, ...asked];
}

/** The names in Who, in the order they first appear. */
export const peopleIn = (items: TodoItem[]) => [...new Set(items.flatMap((item) => item.people))];

export function groupOf(item: TodoItem, saved: Saved, today: string): GroupName {
  if (saved.pinned) return "pinned";
  if (item.due === null) return "none";
  const left = daysLeft(item.due, today);
  return left <= NOW_DAYS ? "now" : left <= MONTH_DAYS ? "month" : "later";
}

/** Whether a row is away from the list: done, not needed or put off. */
export const isAway = (item: TodoItem, saved: Saved) => item.doneInFile || saved.state !== "open";

export interface Arranged {
  groups: { name: GroupName; items: TodoItem[] }[];
  /** Done, not needed and put off, the latest put off first. */
  away: TodoItem[];
  /** How many are overdue or due within 7 days, pinned ones among them. */
  now: number;
}

/**
 * The list in its order, always: pinned, then Now, This month, Later and No date. In each, Must before
 * Should before Could, then the earliest day, then the order of the file. `person` shows one person's rows.
 */
export function arrange(items: TodoItem[], saved: SavedByKey, today: string, person: string | null = null): Arranged {
  const mine = items.filter((item) => person === null || item.people.includes(person));
  const of = (item: TodoItem) => saved[item.key] ?? UNTOUCHED;
  const open = mine.filter((item) => !isAway(item, of(item)));
  const order = new Map(items.map((item, at) => [item, at]));
  const sorted = [...open].sort(
    (a, b) =>
      RANK[a.level] - RANK[b.level] ||
      (a.due ?? "9").localeCompare(b.due ?? "9") ||
      order.get(a)! - order.get(b)!
  );
  return {
    groups: GROUPS.map((name) => ({ name, items: sorted.filter((item) => groupOf(item, of(item), today) === name) }))
      .filter((group) => group.items.length > 0),
    away: mine.filter((item) => isAway(item, of(item))),
    now: open.filter((item) => item.due !== null && daysLeft(item.due, today) <= NOW_DAYS).length,
  };
}

/** The day `days` after `today`, both as 2027-03-15. */
export function dayAfter(today: string, days: number): string {
  const [y, m, d] = today.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

/** What the mark at the start of a row says and how loud it is. */
export function dueMark(item: TodoItem, today: string): { tone: "error" | "warning" | "neutral"; text: string; says: string } {
  if (item.due === null) return { tone: "neutral", text: "—", says: item.by ? `By ${item.by}` : "No date" };
  const left = daysLeft(item.due, today);
  const days = (n: number) => `${n} ${n === 1 ? "day" : "days"}`;
  if (left < 0) return { tone: "error", text: `${-left}d late`, says: `Overdue by ${days(-left)}` };
  if (left === 0) return { tone: "warning", text: "Today", says: "Due today" };
  return { tone: left <= NOW_DAYS ? "warning" : "neutral", text: `${left}d`, says: `${days(left)} left` };
}
