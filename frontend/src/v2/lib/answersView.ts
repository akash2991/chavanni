/** Answers: which questions show under each part of its switch, for a topic and some words to find. */
import type { Block } from "./plainMarkdown";
import type { Category, Plan, Question } from "./planning";

/** `yours` waits for someone in the family, `theirs` for the CA or an adviser, `unsorted` has a status we don't know. */
export type AnswerView = "yours" | "theirs" | "answered" | "unsorted";

export const VIEW_LABELS: Record<AnswerView, { long: string; short: string }> = {
  yours: { long: "Waiting for you", short: "Waiting" },
  theirs: { long: "For the CA or adviser", short: "CA, adviser" },
  answered: { long: "Answered", short: "Answered" },
  unsorted: { long: "No status", short: "No status" },
};

export function viewOf(asked: Question): AnswerView {
  const kind = asked.status?.kind;
  if (kind === "needs") return "yours";
  if (kind === "ca" || kind === "adviser") return "theirs";
  return kind === "answered" || kind === "partly" ? "answered" : "unsorted";
}

const textOf = (block: Block): string =>
  block.kind === "list" ? block.items.map((item) => item.text).join(" ")
    : block.kind === "table" ? [block.head, ...block.rows.map((row) => row.cells)].flat().join(" ")
    : block.text;

/** Every word of the question and its answer has to be in it somewhere. */
function has(asked: Question, words: string[]) {
  if (words.length === 0) return true;
  const all = [asked.title, asked.short ?? "", asked.next ?? "", asked.status?.text ?? "", ...asked.details.map(textOf)]
    .join(" ").toLowerCase();
  return words.every((word) => all.includes(word));
}

export const topicName = (category: Category) => category.name ?? "Other questions";

export interface AnswerList {
  counts: Record<AnswerView, number>;
  /** The questions of `view`, under their topics, in the order of the file. */
  topics: { category: Category; questions: Question[] }[];
}

/** `topic` is the place of a category in the file, or null for all. */
export function listAnswers(plan: Plan, view: AnswerView, topic: number | null, find: string): AnswerList {
  const words = find.toLowerCase().split(/\s+/).filter(Boolean);
  const counts: Record<AnswerView, number> = { yours: 0, theirs: 0, answered: 0, unsorted: 0 };
  const topics: AnswerList["topics"] = [];
  plan.categories.forEach((category, at) => {
    if (topic !== null && topic !== at) return;
    const found = category.questions.filter((asked) => has(asked, words));
    for (const asked of found) counts[viewOf(asked)] += 1;
    const questions = found.filter((asked) => viewOf(asked) === view);
    if (questions.length > 0) topics.push({ category, questions });
  });
  return { counts, topics };
}

/** The part a page opens on: what waits for you, if anything does. */
export const firstView = (plan: Plan): AnswerView =>
  plan.categories.some((category) => category.questions.some((asked) => viewOf(asked) === "yours")) ? "yours" : "answered";
