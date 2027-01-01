import { expect, it } from "vitest";
import { daysLeft, keyFrom, maskPlanText, partFor, placeLink, readPlan, readPlanMasked } from "./planning";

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
    { key: "step:write-a-will", level: "should", done: true, what: "Write a will", who: "Asha", by: "2027-02-01", due: "2027-02-01", why: "Nothing is written down", places: [], more: ["Cost: ₹5,000"] },
    { key: "step:raise-the-term-cover", level: "should", done: false, what: "Raise the term cover", who: "Ravi", by: "2027-03-31", due: "2027-03-31", why: "Cover is 4 times income", places: [], more: [] },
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
    key: "q:asked-before-a-category", step: null, title: "Asked before a category", status: null, short: "Some text", next: null,
    details: [{ kind: "text", text: "Status: Answered" }], places: [], unknownPlaces: [],
  });
  expect(plan.steps.map((s) => [s.done, s.what, s.more])).toEqual([[false, "Do this", ["because"]], [true, "Did that", []]]);
  expect(plan.stepNotes.map((b) => b.kind)).toEqual(["table", "heading"]);
});

it("hides amounts however they are written, and keeps dates and percentages", () => {
  expect(maskPlanText("₹50,00,000 or Rs. 5,000 or INR 1,200.50 or 25 lakh or 1.5 crore by 2027-03-31 at 7.1%")).toBe(
    "₹•••• or Rs. •••• or INR •••• or •••• lakh or •••• crore by 2027-03-31 at 7.1%"
  );
});

const PLACED = `## Recommendations
| Do | Who | By | Page | Why |
| --- | --- | --- | --- | --- |
| Pay advance tax | Asha | 2027-03-15 | Tax | The last instalment |
| [x] File the return | Asha | 2026-07-31 | tax | |
| Move the deposit | Ravi | soon | Fixed Deposits, attic | |
| Sell the coins | Ravi | 2027-01-10 | metals,  US  stocks | |
| Call the bank | Ravi | 2027-02-30 | | |

## Tax
Page: tax, Shoebox
About tax.

### Old or new regime?
Status: For the CA
**Ask once Form 16 is in.**

### How much gold is enough?
Page: Metals, Retirement, cupboard
Status: Answered
**A tenth.**

### Where do the funds go?
Status: Answered
Page: MFs
**Index funds.**

## Other
### No page at all?
Status: Answered
**None.**
Page: tax
`;

it("reads where each step and question also shows, by its own line or its category's", () => {
  const plan = readPlan(PLACED);
  expect(plan.steps.map((s) => [s.what, s.due, s.places, s.more])).toEqual([
    ["Pay advance tax", "2027-03-15", ["tax"], []],
    ["File the return", "2026-07-31", ["tax"], []],
    ["Move the deposit", null, ["fixed"], ["Page: attic"]],
    ["Sell the coins", "2027-01-10", ["metals", "us_stocks"], []],
    ["Call the bank", null, [], []],
  ]);
  const [tax, other] = plan.categories;
  expect(tax.notes).toEqual([{ kind: "text", text: "Page: Shoebox" }, { kind: "text", text: "About tax." }]);
  expect(tax.questions.map((q) => [q.places, q.unknownPlaces, q.status?.kind, q.short])).toEqual([
    [["tax"], [], "ca", "Ask once Form 16 is in."],
    [["metals", "epf", "ppf", "nps"], ["cupboard"], "answered", "A tenth."],
    [["funds"], [], "answered", "Index funds."],
  ]);
  // A `Page:` line after the first two lines is part of the answer, as before.
  expect(other.questions[0]).toMatchObject({ places: [], short: "None.", details: [{ kind: "text", text: "Page: tax" }] });
});

it("gives a page its steps still to do, the earliest first, and its questions", () => {
  const plan = readPlan(PLACED);
  expect(partFor(plan, "tax")).toMatchObject({
    steps: [{ what: "Pay advance tax" }], questions: [{ title: "Old or new regime?" }],
  });
  expect(partFor(plan, "metals")).toMatchObject({
    steps: [{ what: "Sell the coins" }], questions: [{ title: "How much gold is enough?" }],
  });
  expect(partFor(plan, "ppf").questions).toHaveLength(1);
  expect(partFor(plan, "loans")).toEqual({ steps: [], questions: [] });
});

it("counts the days left from the day it is given, and knows each place's address", () => {
  expect(daysLeft("2027-03-15", "2027-01-01")).toBe(73);
  expect(daysLeft("2027-01-01", "2027-01-01")).toBe(0);
  expect(daysLeft("2026-12-30", "2027-01-01")).toBe(-2);
  expect(placeLink("tax")).toEqual({ label: "Tax", href: "#tax" });
  expect(placeLink("overview")).toEqual({ label: "Summary", href: "#overview" });
  expect(placeLink("funds")).toEqual({ label: "MFs", href: "#holdings?bucket=funds" });
});

const KEYED = `## Recommendations
| Key | Level | Do | Who | By | Cost |
| --- | --- | --- | --- | --- | --- |
| gst | Must | Get a GST number | Asha | 2027-01-05 | ₹5,000 |
| Adv Tax! | could | Pay ₹50,000 of advance tax | Asha | | |
| | Maybe | Pay ₹50,000 of advance tax | Ravi | | |
| gst | | Another with the same key | | | |

## Tax
### Old or new regime?
Status: Needs Asha
### Old or new regime?
Status: Needs Ravi
`;

it("reads each step's key and level, and shows neither as leftover text", () => {
  const { steps, categories } = readPlan(KEYED);
  expect(steps.map((s) => [s.key, s.level, s.what, s.more])).toEqual([
    ["step:gst", "must", "Get a GST number", ["Cost: ₹5,000"]],
    ["step:adv-tax", "could", "Pay ₹50,000 of advance tax", []],
    // Without a key it is made from the text; an unknown level is Should.
    ["step:pay-50-000-of-advance-tax", "should", "Pay ₹50,000 of advance tax", []],
    ["step:gst-2", "should", "Another with the same key", []],
  ]);
  expect(categories[0].questions.map((q) => q.key)).toEqual(["q:old-or-new-regime", "q:old-or-new-regime-2"]);
  expect(keyFrom("  ••••••234F & Co.  ")).toBe("234f-co");
  expect(keyFrom("₹ !")).toBe("unnamed");
});

it("keeps the same keys when amounts are hidden", () => {
  const hidden = readPlanMasked(KEYED);
  expect(hidden.steps.map((s) => s.key)).toEqual(readPlan(KEYED).steps.map((s) => s.key));
  expect(hidden.steps[2].what).toBe("Pay ₹•••• of advance tax");
  expect(hidden.steps[0].more).toEqual(["Cost: ₹••••"]);
});
