import { expect, it } from "vitest";
import { readPlan } from "./planning";
import { arrange, dayAfter, dueMark, itemsOf, peopleIn, peopleOf, type SavedByKey } from "./todo";

const TODAY = "2027-01-10";
const PLAN = `## Recommendations
| Key | Level | Do | Who | By | Page |
| --- | --- | --- | --- | --- | --- |
| later-could | Could | Read the policy | Asha | 2027-06-01 | insurance |
| soon-should | Should | Renew the car cover | Ravi | 2027-01-15 | insurance |
| late-could | Could | Send the rent receipts | Asha and Ravi | 2027-01-02 | tax |
| soon-must | Must | Get a GST number | Asha | 2027-01-17 | tax |
| month-must | Must | Pay advance tax | Asha, Ravi & the CA | 2027-02-10 | tax |
| month-edge | Should | Book the locker | Ravi | 2027-01-18 | |
| none-must | Must | Write a will | Asha | before the wedding | |
| none-should | | Weigh the bangles | | | metals |
| [x] in-file | Must | Open the account | Asha | 2027-01-01 | |
| today-must | Must | Sign the form | Ravi | 2027-01-10 | |

## Tax
### Old or new regime?
Status: Needs Asha and Ravi
**Depends on the rent.**

Next: Find the receipts

### Is the HRA claimed?
Status: Answered
**Yes.**

### What about the HUF?
Status: For the CA
`;
const items = itemsOf(readPlan(PLAN));
it("leaves out a question whose step is already in the list", () => {
  const settled = (key: string) => readPlan(PLAN.replace("Status: Needs Asha and Ravi", `Status: Needs Asha and Ravi\nKey: ${key}\nPage: tax`));
  expect(itemsOf(settled("soon-must"))).toHaveLength(10);
  expect(itemsOf(settled("no-such-step"))).toHaveLength(11);
  const asked = settled("soon-must").categories[0].questions[0];
  expect(asked).toMatchObject({ places: ["tax"], short: "Depends on the rent.", details: [] });
});
const keys = (saved: SavedByKey = {}, person: string | null = null) =>
  arrange(items, saved, TODAY, person).groups.map((g) => [g.name, g.items.map((i) => i.key.replace(/^step:/, ""))]);

it("lists every step, and each question that waits for someone", () => {
  expect(items).toHaveLength(11);
  expect(items[10]).toMatchObject({
    key: "q:old-or-new-regime", what: "Old or new regime?", who: "Asha and Ravi", people: ["Asha", "Ravi"],
    due: null, level: "should", places: [],
  });
  expect(items[6]).toMatchObject({ due: null, by: "before the wedding" });
});

it("orders by group, then Must before Should before Could, then the earliest day", () => {
  expect(keys()).toEqual([
    ["now", ["today-must", "soon-must", "soon-should", "late-could"]],
    ["month", ["month-must", "month-edge"]],
    ["later", ["later-could"]],
    ["none", ["none-must", "none-should", "q:old-or-new-regime"]],
  ]);
  expect(arrange(items, {}, TODAY).now).toBe(4);
});

it("puts a row due in exactly 7 days in Now and in 31 days in This month", () => {
  const at = (today: string) => arrange(items, {}, today).groups.find((g) => g.items.some((i) => i.key === "step:month-must"))!.name;
  expect([at("2027-01-09"), at("2027-01-10"), at("2027-02-03"), at("2027-02-04"), at("2027-03-01")]).toEqual([
    "later", "month", "now", "now", "now",
  ]);
});

it("keeps pinned rows first, in the same order among themselves", () => {
  const saved: SavedByKey = {
    "step:later-could": { state: "open", until: null, pinned: true },
    "step:none-must": { state: "open", until: null, pinned: true },
    "step:today-must": { state: "open", until: null, pinned: true },
  };
  expect(keys(saved)[0]).toEqual(["pinned", ["today-must", "none-must", "later-could"]]);
  expect(keys(saved)[1]).toEqual(["now", ["soon-must", "soon-should", "late-could"]]);
  // A pinned row that is due now still counts as Now.
  expect(arrange(items, saved, TODAY).now).toBe(4);
});

it("takes done, not needed and put off rows out of the list, and out of the count", () => {
  const saved: SavedByKey = {
    "step:today-must": { state: "done", until: null, pinned: false },
    "step:soon-must": { state: "later", until: "2027-01-17", pinned: true },
    "q:old-or-new-regime": { state: "not_needed", until: null, pinned: false },
  };
  const list = arrange(items, saved, TODAY);
  expect(list.groups[0]).toMatchObject({ name: "now", items: [{ what: "Renew the car cover" }, { what: "Send the rent receipts" }] });
  expect(list.now).toBe(2);
  expect(list.away.map((i) => i.what)).toEqual(["Get a GST number", "Open the account", "Sign the form", "Old or new regime?"]);
});

it("shows one person's rows, a shared row for each of them", () => {
  expect(peopleIn(items)).toEqual(["Asha", "Ravi", "the CA"]);
  expect(peopleOf("Asha / Ravi,  the CA")).toEqual(["Asha", "Ravi", "the CA"]);
  expect(peopleOf("Sandy")).toEqual(["Sandy"]);
  expect(keys({}, "Ravi")).toEqual([
    ["now", ["today-must", "soon-should", "late-could"]],
    ["month", ["month-must", "month-edge"]],
    ["none", ["q:old-or-new-regime"]],
  ]);
  expect(keys({}, "the CA")).toEqual([["month", ["month-must"]]]);
  expect(arrange(items, {}, TODAY, "Ravi").away).toEqual([]);
});

it("says how long is left as a short mark", () => {
  const mark = (key: string) => dueMark(items.find((i) => i.key === `step:${key}`)!, TODAY);
  expect(mark("late-could")).toEqual({ tone: "error", text: "8d late", says: "Overdue by 8 days" });
  expect(mark("today-must")).toEqual({ tone: "warning", text: "Today", says: "Due today" });
  expect(mark("soon-must")).toEqual({ tone: "warning", text: "7d", says: "7 days left" });
  expect(mark("month-edge")).toEqual({ tone: "neutral", text: "8d", says: "8 days left" });
  expect(mark("none-must")).toEqual({ tone: "neutral", text: "—", says: "By before the wedding" });
  expect(mark("none-should").says).toBe("No date");
});

it("counts days across a month and a year", () => {
  expect(dayAfter("2027-01-28", 7)).toBe("2027-02-04");
  expect(dayAfter("2026-12-31", 30)).toBe("2027-01-30");
});
