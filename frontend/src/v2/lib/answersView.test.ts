import { expect, it } from "vitest";
import { firstView, listAnswers, viewOf, type AnswerView } from "./answersView";
import { readPlan } from "./planning";

const plan = readPlan(`## Insurance
### Is the term cover enough?
Status: Needs Asha
**No, about four times income.**

| Cover | Amount |
| --- | --- |
| Employer | a small group policy |

### Is the health cover enough?
Status: Partly answered
**Yes for now.**

Next: Ask about a top-up

## Tax
### Old or new regime?
Status: For the CA
### Does the HUF file?
Status: For an adviser
### Is the rent claimed?
Status: Answered
**Yes.**
### What about the coins?
Status: Waiting for the bank
### And the attic?
`);
const titles = (view: AnswerView, topic: number | null, find: string) =>
  listAnswers(plan, view, topic, find).topics.map((t) => [t.category.name, t.questions.map((q) => q.title)]);

it("sorts each status under one part of the switch", () => {
  const all = plan.categories.flatMap((c) => c.questions);
  expect(all.map(viewOf)).toEqual(["yours", "answered", "theirs", "theirs", "answered", "unsorted", "unsorted"]);
  expect(listAnswers(plan, "yours", null, "").counts).toEqual({ yours: 1, theirs: 2, answered: 2, unsorted: 2 });
  expect(firstView(plan)).toBe("yours");
  expect(firstView(readPlan("### Q\nStatus: For the CA\n"))).toBe("answered");
});

it("lists one part under its topics, for one topic or all", () => {
  expect(titles("answered", null, "")).toEqual([["Insurance", ["Is the health cover enough?"]], ["Tax", ["Is the rent claimed?"]]]);
  expect(titles("answered", 1, "")).toEqual([["Tax", ["Is the rent claimed?"]]]);
  expect(titles("yours", 1, "")).toEqual([]);
  expect(listAnswers(plan, "yours", 1, "").counts).toEqual({ yours: 0, theirs: 2, answered: 1, unsorted: 2 });
});

it("finds words in the question, the answer, the next step and the details", () => {
  expect(listAnswers(plan, "yours", null, "cover").counts).toMatchObject({ yours: 1, answered: 1, theirs: 0 });
  expect(titles("answered", null, "TOP-UP ask")).toEqual([["Insurance", ["Is the health cover enough?"]]]);
  expect(titles("yours", null, "group policy")).toEqual([["Insurance", ["Is the term cover enough?"]]]);
  expect(titles("yours", null, "group nothing")).toEqual([]);
});
