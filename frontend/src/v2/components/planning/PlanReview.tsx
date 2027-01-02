import React from "react";
import { Card } from "../../../components/ui";
import { usePlan } from "../../hooks/usePlan";
import { partFor } from "../../lib/planning";
import { QuestionRow } from "./QuestionRow";

/** What the plan says of one asset type, as a report: its questions with their answers, the first one open. */
export const PlanReview: React.FC<{ place: string; privacy: boolean }> = ({ place, privacy }) => {
  const { plan } = usePlan(privacy);
  const questions = plan ? partFor(plan, place).questions : [];
  return (
    <Card as="ul" aria-label="Review" className="divide-y divide-rule">
      {questions.map((asked, at) => <QuestionRow key={asked.key} asked={asked} unfolded={at === 0} />)}
    </Card>
  );
};
