import React, { useId, useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { Badge, Button, Card, Tabs, type Tone } from "../../components/ui";
import { ChevronDown, ChevronRight } from "../../components/ui/icons";
import { LoadError } from "../components/LoadError";
import { Part, Tick, Words } from "../components/PlainMarkdown";
import { useLoaded } from "../hooks/useLoaded";
import { maskPlanText, readPlan, type Category, type Question, type StatusKind, type Step } from "../lib/planning";

const TONE: Record<StatusKind, Tone> = {
  answered: "gain", partly: "highlight", needs: "warning", ca: "accent", adviser: "accent", other: "neutral",
};
const ALL = "all";

const StepRow: React.FC<{ step: Step }> = ({ step }) => (
  <li className="flex gap-2.5 px-4 py-2 text-sm">
    <Tick done={step.done} says={{ done: "Done", open: "To do" }} />
    <div className="min-w-0 flex-1">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className={step.done ? "text-ink-muted line-through" : "font-semibold"}><Words text={step.what} /></span>
        {step.who && <Badge><span className="sr-only">Who: </span>{step.who}</Badge>}
        {step.by && <span className="whitespace-nowrap text-xs text-ink-muted">By {step.by}</span>}
      </div>
      {[step.why, ...step.more].filter(Boolean).map((line, i) => (
        <p key={i} className="max-w-4xl text-ink-muted"><Words text={line} /></p>
      ))}
    </div>
  </li>
);

const QuestionRow: React.FC<{ asked: Question }> = ({ asked }) => {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <h3 id={`${id}-q`} className="min-w-0 max-w-4xl text-base font-semibold">{asked.title}</h3>
        <Badge tone={asked.status ? TONE[asked.status.kind] : "neutral"} className="max-w-full whitespace-normal! h-auto! min-h-5">
          <span className="sr-only">Status: </span>
          {asked.status?.text ?? "No status"}
        </Badge>
      </div>
      {asked.short && <p className="mt-1 max-w-4xl text-sm"><Words text={asked.short} /></p>}
      {asked.next && (
        <p className="mt-1 max-w-4xl text-sm text-ink-muted">
          <span className="font-semibold text-ink">Next:</span> <Words text={asked.next} />
        </p>
      )}
      {asked.details.length > 0 && (
        <>
          <Button
            variant="ghost" size="sm" className="mt-1 -ml-2.5" aria-expanded={open} aria-controls={`${id}-d`}
            aria-describedby={`${id}-q`} icon={open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
            onClick={() => setOpen((was) => !was)}
          >
            Details and sources
          </Button>
          <div id={`${id}-d`} hidden={!open} className="mt-1 space-y-2 border-l-2 border-rule pl-3">
            {open && asked.details.map((block, i) => <Part key={i} block={block} />)}
          </div>
        </>
      )}
    </li>
  );
};

const CategoryPart: React.FC<{ category: Category; questions: Question[]; named: boolean }> = ({
  category, questions, named,
}) => (
  <section className="space-y-2">
    {named && <h2 className="pt-2 text-lg font-semibold tracking-tight">{category.name ?? "Other questions"}</h2>}
    {category.notes.map((block, i) => <Part key={i} block={block} />)}
    {questions.length > 0 && (
      <Card as="ul" className="divide-y divide-rule">
        {questions.map((asked, i) => <QuestionRow key={`${i} ${asked.title}`} asked={asked} />)}
      </Card>
    )}
  </section>
);

/** `PLANNING.md` from the data folder: what to do, then the questions by category. It is only read. */
export const PlanningPage: React.FC<{ privacy: boolean }> = ({ privacy }) => {
  const { data, failed, retry } = useLoaded<components["schemas"]["OwnNoteResponse"]>("/api/planning", 0);
  const [chosen, setChosen] = useState("0");
  const [waiting, setWaiting] = useState(false);
  const text = data?.text ?? null;
  const plan = useMemo(() => (text === null ? null : readPlan(privacy ? maskPlanText(text) : text)), [text, privacy]);
  if (failed) return <LoadError title="The plan couldn't be opened" message={failed} onRetry={retry} />;
  if (!data) return <p role="status" className="text-sm text-ink-muted">Loading…</p>;
  if (!plan) {
    return (
      <div className="space-y-3">
        <h1 className="text-2xl font-semibold tracking-tight">Financial planning</h1>
        <p className="max-w-4xl text-sm text-ink-muted">
          There is no PLANNING.md in the data folder. Put one there, beside MISSING.md, and this page shows it. The user
          guide has the layout.
        </p>
      </div>
    );
  }
  const shown = (category: Category) => category.questions.filter((q) => !waiting || q.status?.kind === "needs");
  const questions = plan.categories.flatMap((category) => category.questions);
  const waitingCount = questions.filter((q) => q.status?.kind === "needs").length;
  const toDo = plan.steps.filter((step) => !step.done).length;
  const tabs = [
    ...plan.categories.map((category, at) => ({
      value: String(at), label: category.name ?? "Other questions", count: shown(category).length,
    })),
    { value: ALL, label: "All", count: plan.categories.reduce((n, category) => n + shown(category).length, 0) },
  ];
  const several = plan.categories.length > 1;
  const open = several ? chosen : ALL;
  const listed = plan.categories.filter(
    (category, at) => (open === ALL || open === String(at)) && (!waiting || shown(category).length > 0)
  );
  return (
    <div className="space-y-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{plan.title ?? "Financial planning"}</h1>
        {plan.updated && <p className="text-xs text-ink-muted">Updated {plan.updated}</p>}
      </div>
      {plan.intro.map((block, i) => <Part key={i} block={block} />)}
      {(plan.steps.length > 0 || plan.stepNotes.length > 0) && (
        <section className="space-y-2">
          <div className="flex flex-wrap items-baseline gap-x-3">
            <h2 className="text-lg font-semibold tracking-tight">Recommendations</h2>
            {plan.steps.length > 0 && <p className="text-sm text-ink-muted">{toDo} of {plan.steps.length} to do</p>}
          </div>
          {plan.steps.length > 0 && (
            <Card as="ul" className="divide-y divide-rule">
              {plan.steps.map((step, i) => <StepRow key={i} step={step} />)}
            </Card>
          )}
          {plan.stepNotes.map((block, i) => <Part key={i} block={block} />)}
        </section>
      )}
      {questions.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
          <h2 className={several || plan.categories[0]?.name ? "sr-only" : "text-lg font-semibold tracking-tight"}>Questions</h2>
          {several && <Tabs label="Categories" value={open} onValueChange={setChosen} items={tabs} className="min-w-[min(100%,20rem)] flex-1" />}
          <Button size="sm" aria-pressed={waiting} onClick={() => setWaiting((was) => !was)}>
            Needs an answer ({waitingCount})
          </Button>
        </div>
      )}
      {listed.map((category, at) => (
        <CategoryPart
          key={`${at} ${category.name}`} category={category} questions={shown(category)}
          named={open === ALL && (several || category.name !== null)}
        />
      ))}
      {waiting && listed.length === 0 && (
        <p role="status" className="text-sm text-ink-muted">No question here needs an answer.</p>
      )}
    </div>
  );
};
