import React, { useId, useState } from "react";
import { Badge, Button, buttonClass, Card, type Tone } from "../../../components/ui";
import { ChevronDown, ChevronRight } from "../../../components/ui/icons";
import { formatDayMonth } from "../../../lib/istDate";
import { usePlan } from "../../hooks/usePlan";
import { daysLeft, partFor, type Step } from "../../lib/planning";
import { useTodo } from "../../hooks/useTodo";
import { Words } from "../PlainMarkdown";
import { QuestionRow } from "./QuestionRow";

const SOON = 30;
const FIRST = 3;
const days = (n: number) => `${n} ${n === 1 ? "day" : "days"}`;

function due(left: number): { tone: Tone; text: string } {
  if (left < 0) return { tone: "error", text: `Overdue by ${days(-left)}` };
  if (left === 0) return { tone: "warning", text: "Due today" };
  return { tone: left <= SOON ? "warning" : "neutral", text: `${days(left)} left` };
}

/** One step to do: the days left and the day first, since that is what is acted on. */
const DueRow: React.FC<{ step: Step; today: string }> = ({ step, today }) => {
  const mark = step.due === null ? null : due(daysLeft(step.due, today));
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1.5 text-sm sm:flex-nowrap">
      <span className="flex shrink-0 items-center gap-2 sm:w-52">
        {mark && <Badge tone={mark.tone}>{mark.text}</Badge>}
        {(step.due ?? step.by) && (
          <span className="whitespace-nowrap text-xs text-ink-muted">
            <span className="sr-only">By </span>
            {step.due === null ? step.by : formatDayMonth(step.due, new Date(today))}
          </span>
        )}
      </span>
      {/* On a phone the step is the second line, under its day and who does it. */}
      <span className="order-last min-w-0 basis-full font-semibold sm:order-none sm:basis-auto sm:flex-1"><Words text={step.what} /></span>
      {step.who && <Badge><span className="sr-only">Who: </span>{step.who}</Badge>}
    </li>
  );
};

const PlanLink: React.FC<{ href: string; children: React.ReactNode }> = ({ href, children }) => (
  <a href={href} className={buttonClass("link", "sm", "min-h-6 shrink-0")}>{children} →</a>
);

/**
 * The part of `PLANNING.md` that belongs to one page or asset filter: what is still to do, the earliest first, and
 * its questions behind one row. Nothing at all without a file or without anything for this place. A step
 * marked done, not needed or put off on To do isn't shown here either.
 */
export const PlanBlock: React.FC<{ place: string; privacy: boolean }> = ({ place, privacy }) => {
  const { plan, today } = usePlan(privacy);
  const { saved } = useTodo();
  const [all, setAll] = useState(false);
  const [answers, setAnswers] = useState(false);
  const id = useId();
  if (!plan || !today) return null;
  const part = partFor(plan, place);
  // Until the server has said what was triaged, no step shows: one marked done must not flash up.
  const steps = saved === null ? [] : part.steps.filter((step) => (saved[step.key]?.state ?? "open") === "open");
  const { questions } = part;
  if (steps.length + questions.length === 0) return null;
  return (
    <Card as="section" aria-labelledby={`${id}-t`}>
      <div className="flex flex-wrap items-center justify-between gap-x-3 px-3 pt-1.5">
        <h2 id={`${id}-t`} className="cv-eyebrow">To do and answers</h2>
        <PlanLink href="#todo">All to do</PlanLink>
      </div>
      {steps.length > 0 && (
        <ul aria-label="To do" className="divide-y divide-rule">
          {(all ? steps : steps.slice(0, FIRST)).map((step) => <DueRow key={step.key} step={step} today={today} />)}
        </ul>
      )}
      {(steps.length > FIRST || questions.length > 0) && (
        <div className="flex flex-wrap items-center gap-x-1 px-0.5 pb-0.5">
          {steps.length > FIRST && (
            <Button variant="ghost" size="sm" aria-expanded={all} onClick={() => setAll((was) => !was)}>
              {all ? `Show the first ${FIRST}` : `Show all ${steps.length}`}
            </Button>
          )}
          {questions.length > 0 && (
            <Button
              variant="ghost" size="sm" aria-expanded={answers} aria-controls={`${id}-q`}
              icon={answers ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
              onClick={() => setAnswers((was) => !was)}
            >
              Questions and answers ({questions.length})
            </Button>
          )}
        </div>
      )}
      {questions.length > 0 && (
        <ul id={`${id}-q`} hidden={!answers} aria-label="Questions and answers" className="divide-y divide-rule border-t border-rule">
          {answers && questions.map((asked, i) => <QuestionRow key={`${i} ${asked.title}`} asked={asked} />)}
        </ul>
      )}
    </Card>
  );
};
