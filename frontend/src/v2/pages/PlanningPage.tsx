import React, { useId, useState } from "react";
import { Button, buttonClass, Card, Input, SegmentedControl, Select } from "../../components/ui";
import { ChevronDown, ChevronRight, Search } from "../../components/ui/icons";
import { LoadError } from "../components/LoadError";
import { Part } from "../components/PlainMarkdown";
import { QuestionRow } from "../components/planning/QuestionRow";
import { usePlan } from "../hooks/usePlan";
import { takeAsked } from "../lib/answerLink";
import { firstView, listAnswers, topicName, VIEW_LABELS, viewOf, type AnswerView } from "../lib/answersView";

const ALL = "all";
const VIEWS: readonly AnswerView[] = ["yours", "theirs", "answered", "unsorted"];

/**
 * The questions of `PLANNING.md` and their answers. A switch at the top says how many wait for you, how
 * many are with the CA or an adviser and how many are answered, and shows one of the three. What to do
 * is on To do.
 */
export const PlanningPage: React.FC<{ privacy: boolean }> = ({ privacy }) => {
  const { loaded, plan, failed, retry } = usePlan(privacy, true);
  const [chosen, setChosen] = useState<AnswerView | null>(null);
  const [topic, setTopic] = useState(ALL);
  const [find, setFind] = useState("");
  const [about, setAbout] = useState(false);
  // The question a link on another page asked for.
  const [asked] = useState(takeAsked);
  const id = useId();
  if (failed) return <LoadError title="The plan couldn't be opened" message={failed} onRetry={retry} />;
  if (!loaded) return <p role="status" className="text-sm text-ink-muted">Loading…</p>;
  if (!plan) {
    return (
      <div className="space-y-3">
        <h1 className="text-2xl font-semibold tracking-tight">Answers</h1>
        <p className="max-w-4xl text-sm text-ink-muted">
          There is no PLANNING.md in the data folder. Put one there, beside MISSING.md, and this page shows it. The user
          guide has the layout.
        </p>
      </div>
    );
  }
  const wanted = asked === null ? undefined : plan.categories.flatMap((c) => c.questions).find((q) => q.key === asked);
  const view = chosen ?? (wanted ? viewOf(wanted) : firstView(plan));
  const at = topic === ALL || !plan.categories[Number(topic)] ? null : Number(topic);
  const { counts, topics } = listAnswers(plan, view, at, find);
  const whole = listAnswers(plan, view, null, "");
  const notes = [...plan.intro, ...plan.stepNotes];
  const category = at === null ? null : plan.categories[at];
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h1 className="text-2xl font-semibold tracking-tight">Answers</h1>
          {plan.updated && <p className="text-xs text-ink-muted">Updated {plan.updated}</p>}
        </div>
        <a href="#todo" className={buttonClass("link", "sm", "min-h-6")}>What to do is on To do →</a>
      </div>
      <SegmentedControl
        label="Show" fill value={view} onValueChange={setChosen}
        items={VIEWS.filter((name) => name !== "unsorted" || whole.counts.unsorted > 0).map((name) => ({
          value: name,
          label: (
            <span className="inline-flex items-center gap-1.5">
              <span className="sm:hidden" aria-hidden>{VIEW_LABELS[name].short}</span>
              <span className="max-sm:sr-only">{VIEW_LABELS[name].long}</span>
              <span className="font-mono-figure text-xs">{counts[name]}</span>
            </span>
          ),
        }))}
      />
      <div className="flex flex-wrap items-center gap-2">
        {plan.categories.length > 1 && (
          <Select
            label="Topic" size="sm" className="w-52" value={topic} onValueChange={setTopic}
            options={[
              { value: ALL, label: "All topics" },
              ...plan.categories.map((c, n) => ({ value: String(n), label: topicName(c) })),
            ]}
          />
        )}
        <div className="min-w-40 max-w-sm flex-1">
          <Input
            type="search" size="sm" icon={<Search aria-hidden />} aria-label="Find in questions and answers"
            placeholder="Find in questions and answers" value={find} onChange={(e) => setFind(e.target.value)}
          />
        </div>
        {notes.length > 0 && (
          <Button
            variant="ghost" size="sm" aria-expanded={about} aria-controls={`${id}-about`}
            icon={about ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
            onClick={() => setAbout((was) => !was)}
          >
            About this plan
          </Button>
        )}
      </div>
      <div id={`${id}-about`} hidden={!about} className="max-w-4xl space-y-2">
        {about && (
          <>
            {plan.title && <p className="text-sm font-semibold">{plan.title}</p>}
            {notes.map((block, i) => <Part key={i} block={block} />)}
          </>
        )}
      </div>
      {category && category.notes.map((block, i) => <Part key={i} block={block} />)}
      {topics.map((part, n) => (
        <section key={`${n} ${part.category.name}`} className="space-y-1.5">
          {(plan.categories.length > 1 || part.category.name !== null) && (
            <h2 className="cv-eyebrow pt-1">{topicName(part.category)}</h2>
          )}
          <Card as="ul" className="divide-y divide-rule">
            {part.questions.map((q) => <QuestionRow key={q.key} asked={q} startOpen={q.key === asked} />)}
          </Card>
        </section>
      ))}
      {topics.length === 0 && (
        <p role="status" className="text-sm text-ink-muted">
          {find || at !== null ? "Nothing here fits. Another part of the switch may have it." : "Nothing here."}
        </p>
      )}
    </div>
  );
};
