import { expect, it } from "vitest";
import { maskPlanText, readPlan } from "./planning";

const PLAN = `# Financial planning
Updated: 2027-01-01
Questions for Asha and Ravi.

## Recommendations
| Do | Who | By | Why | Cost |
| --- | --- | --- | --- | --- |
| [x] Write a will | Asha | 2027-02-01 | Nothing is written down | ₹5,000 |
| Raise the term cover | Ravi | 2027-03-31 | Cover is 4 times income | |

A note under the table.

## Insurance
About cover.

### Is the term cover enough?
Status: Needs Asha
**No. Cover is ₹50,00,000,
about 4 times income.**

A detail paragraph.

- One point
- [x] A ticked point

| Cover | Amount |
| --- | --- |
| Now | ₹50,00,000 |

Next: Ask for two quotes

### Is the health cover enough?
Status: Answered.
**Yes.** It was raised in **2026**.

## Tax
### Old or new regime?
Status: For the CA
Not in bold.
### Nothing written
### An odd one
Status: Waiting for the bank
Next: Call them
`;

it("reads the title, the date, the steps and the questions by category", () => {
  const plan = readPlan(PLAN);
  expect(plan.title).toBe("Financial planning");
  expect(plan.updated).toBe("2027-01-01");
  expect(plan.intro).toEqual([{ kind: "text", text: "Questions for Asha and Ravi." }]);
  expect(plan.steps).toEqual([
    { done: true, what: "Write a will", who: "Asha", by: "2027-02-01", why: "Nothing is written down", more: ["Cost: ₹5,000"] },
    { done: false, what: "Raise the term cover", who: "Ravi", by: "2027-03-31", why: "Cover is 4 times income", more: [] },
  ]);
  expect(plan.stepNotes).toEqual([{ kind: "text", text: "A note under the table." }]);
  expect(plan.categories.map((c) => [c.name, c.questions.length])).toEqual([["Insurance", 2], ["Tax", 3]]);
  expect(plan.categories[0].notes).toEqual([{ kind: "text", text: "About cover." }]);
});

it("reads each question's status, short answer, details and next step", () => {
  const [insurance, tax] = readPlan(PLAN).categories;
  const [term, health] = insurance.questions;
  expect(term.status).toEqual({ kind: "needs", text: "Needs Asha" });
  expect(term.short).toBe("No. Cover is ₹50,00,000, about 4 times income.");
  expect(term.next).toBe("Ask for two quotes");
  expect(term.details.map((b) => b.kind)).toEqual(["text", "list", "table"]);
  expect(health.status).toEqual({ kind: "answered", text: "Answered" });
  expect(health.short).toBe("**Yes.** It was raised in **2026**.");
  expect(tax.questions.map((q) => [q.status?.kind ?? null, q.short, q.next])).toEqual([
    ["ca", "Not in bold.", null],
    [null, null, null],
    ["other", null, "Call them"],
  ]);
});

it.each([
  ["Answered", "answered"],
  ["Partly answered", "partly"],
  ["Needs Ravi", "needs"],
  ["needs the family", "needs"],
  ["For the CA", "ca"],
  ["For an adviser", "adviser"],
  ["Needs", "other"],
  ["Done", "other"],
])("knows the status %s", (written, kind) => {
  expect(readPlan(`### Q\nStatus: ${written}\n`).categories[0].questions[0].status).toEqual({ kind, text: written });
});

it("keeps what it doesn't understand", () => {
  const plan = readPlan(
    "Before the title\r\n# A title\r\n### Asked before a category\r\nSome text\r\nStatus: Answered\r\n\r\n" +
      "## Recommendations\n- [ ] Do this\n  - because\n- [X] Did that\n| A | B |\n| --- | --- |\n| 1 | 2 |\n### Not a question\n"
  );
  expect(plan.title).toBeNull();
  expect(plan.intro).toEqual([
    { kind: "text", text: "Before the title" },
    { kind: "heading", level: 1, text: "A title" },
  ]);
  const [asked] = plan.categories[0].questions;
  expect(plan.categories[0].name).toBeNull();
  expect(asked).toEqual({
    title: "Asked before a category", status: null, short: "Some text", next: null,
    details: [{ kind: "text", text: "Status: Answered" }],
  });
  expect(plan.steps.map((s) => [s.done, s.what, s.more])).toEqual([[false, "Do this", ["because"]], [true, "Did that", []]]);
  expect(plan.stepNotes.map((b) => b.kind)).toEqual(["table", "heading"]);
});

it("hides amounts however they are written, and keeps dates and percentages", () => {
  expect(maskPlanText("₹50,00,000 or Rs. 5,000 or INR 1,200.50 or 25 lakh or 1.5 crore by 2027-03-31 at 7.1%")).toBe(
    "₹•••• or Rs. •••• or INR •••• or •••• lakh or •••• crore by 2027-03-31 at 7.1%"
  );
});
