import React, { useId, useState } from "react";
import { Badge, Button, buttonClass, Card, type Tone } from "../../../components/ui";
import { ChevronDown, ChevronRight } from "../../../components/ui/icons";
import { formatDayMonth } from "../../../lib/istDate";
import { usePlan } from "../../hooks/usePlan";
import { daysLeft, dueWithin, partFor, placeLink, type Step } from "../../lib/planning";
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
const DueRow: React.FC<{ step: Step; today: string; link?: React.ReactNode }> = ({ step, today, link }) => {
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
      {link}
    </li>
  );
};

const PlanLink: React.FC<{ href: string; children: React.ReactNode }> = ({ href, children }) => (
  <a href={href} className={buttonClass("link", "sm", "min-h-6 shrink-0")}>{children} →</a>
);

/**
 * The part of `PLANNING.md` that belongs to one page or asset filter: what is still to do, the earliest first, and
 * its questions behind one row. Nothing at all without a file or without anything for this place.
 */
export const PlanBlock: React.FC<{ place: string; privacy: boolean }> = ({ place, privacy }) => {
  const { plan, today } = usePlan(privacy);
  const [all, setAll] = useState(false);
  const [answers, setAnswers] = useState(false);
  const id = useId();
  if (!plan || !today) return null;
  const { steps, questions } = partFor(plan, place);
  if (steps.length + questions.length === 0) return null;
  return (
    <Card as="section" aria-labelledby={`${id}-t`}>
      <div className="flex flex-wrap items-center justify-between gap-x-3 px-3 pt-1.5">
        <h2 id={`${id}-t`} className="cv-eyebrow">To do and answers</h2>
        <PlanLink href="#planning">Full plan</PlanLink>
      </div>
      {steps.length > 0 && (
        <ul aria-label="To do" className="divide-y divide-rule">
          {(all ? steps : steps.slice(0, FIRST)).map((step, i) => <DueRow key={i} step={step} today={today} />)}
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

/** On Attention: the plan's steps that are overdue or due within 30 days, each with the page it belongs to. */
export const PlanDue: React.FC<{ privacy: boolean }> = ({ privacy }) => {
  const { plan, today } = usePlan(privacy);
  const steps = plan && today ? dueWithin(plan, today, SOON) : [];
  if (!today || steps.length === 0) return null;
  return (
    <section className="min-w-0 space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Due in the plan</h2>
      <Card as="ul" className="divide-y divide-rule">
        {steps.map((step, i) => {
          const to = step.places[0] === undefined ? { label: "Full plan", href: "#planning" } : placeLink(step.places[0]);
          return <DueRow key={i} step={step} today={today} link={<PlanLink href={to.href}>{to.label}</PlanLink>} />;
        })}
      </Card>
    </section>
  );
};
