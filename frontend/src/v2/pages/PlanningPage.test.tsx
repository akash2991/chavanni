// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { forgetAnswers } from "../lib/answers";
import { askFor } from "../lib/answerLink";
import { PlanningPage } from "./PlanningPage";

const TEXT = `# Planning for Asha
Updated: 2027-01-01
What to decide this year.

## Recommendations
| Do | Who | By | Why |
| --- | --- | --- | --- |
| [x] Write a will | Asha | 2027-02-01 | Nothing is written down |
| Raise the term cover | Ravi | 2027-03-31 | Cover is ₹50,00,000 |

## Insurance
### Is the term cover enough?
Status: Needs Asha
**No: cover is ₹50,00,000.**

See [the insurer's page](https://example.com/cover) and https://example.org/terms.
Not a link: [bad](javascript:alert(1)) or http://example.net <img src=x>

Next: Ask for two quotes

### Is the health cover enough?
Status: Answered
**Yes, since 2026.**

### Is the car cover enough?
Status: Partly answered
**Mostly.**

## Tax
### Old or new regime?
Status: For the CA
**Ask once Form 16 is in.**
`;
const answer = (text: string | null) =>
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ text, today: "2027-01-01" }), { status: 200 })));
afterEach(() => {
  cleanup();
  forgetAnswers();
  vi.unstubAllGlobals();
});

const shown = () => screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
const part = (name: RegExp) => within(screen.getByRole("group", { name: "Show" })).getByRole("button", { name });

it("opens on what waits for you, with a count for each part of the switch", async () => {
  answer(TEXT);
  render(<PlanningPage privacy={false} />);
  expect(await screen.findByRole("heading", { level: 1, name: "Answers" })).toBeTruthy();
  expect(screen.getByText("Updated 2027-01-01")).toBeTruthy();
  expect(within(screen.getByRole("group", { name: "Show" })).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "WaitingWaiting for you1", "CA, adviserFor the CA or adviser1", "AnsweredAnswered2",
  ]);
  expect(part(/Waiting for you/).getAttribute("aria-pressed")).toBe("true");
  expect(shown()).toEqual(["Is the term cover enough?"]);
  expect(screen.getByText("Needs Asha").textContent).toBe("Status: Needs Asha");
  expect(screen.getByText("No: cover is ₹50,00,000.")).toBeTruthy();
  // What to do has its own page.
  expect(screen.queryByText("Raise the term cover")).toBeNull();
  expect(screen.getByRole("link", { name: /To do/ }).getAttribute("href")).toBe("#todo");
  fireEvent.click(part(/Answered/));
  expect(shown()).toEqual(["Is the health cover enough?", "Is the car cover enough?"]);
  expect(screen.getAllByText("Status:", { exact: false }).map((el) => el.parentElement!.textContent)).toEqual(["Status: Answered", "Status: Partly"]);
  fireEvent.click(part(/CA or adviser/));
  expect(shown()).toEqual(["Old or new regime?"]);
  expect(screen.getByRole("heading", { level: 2, name: "Tax" })).toBeTruthy();
});

it("opens on Answered when nothing waits for you", async () => {
  answer("## Tax\n### Old or new regime?\nStatus: For the CA\n### Is the rent claimed?\nStatus: Answered\n### And this?\n");
  render(<PlanningPage privacy={false} />);
  await screen.findByRole("heading", { level: 1, name: "Answers" });
  expect(part(/Answered/).getAttribute("aria-pressed")).toBe("true");
  expect(shown()).toEqual(["Is the rent claimed?"]);
  // A question without a status we know is never lost.
  fireEvent.click(part(/No status/));
  expect(shown()).toEqual(["And this?"]);
});

it("filters by topic and by words in questions and answers", async () => {
  answer(TEXT);
  render(<PlanningPage privacy={false} />);
  const find = await screen.findByRole("searchbox", { name: "Find in questions and answers" });
  fireEvent.change(find, { target: { value: "form 16" } });
  expect(screen.queryAllByRole("heading", { level: 3 })).toEqual([]);
  expect(screen.getByRole("status").textContent).toContain("Another part of the switch may have it");
  expect(part(/CA or adviser/).textContent).toMatch(/1$/);
  expect(part(/Answered/).textContent).toMatch(/0$/);
  fireEvent.click(part(/CA or adviser/));
  expect(shown()).toEqual(["Old or new regime?"]);
});

it("opens the question a link on another page asked for", async () => {
  answer(TEXT);
  askFor("q:old-or-new-regime");
  render(<PlanningPage privacy={false} />);
  await screen.findByRole("heading", { level: 1, name: "Answers" });
  expect(part(/CA or adviser/).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("button", { name: /Old or new regime/ }).getAttribute("aria-expanded")).toBe("true");
});

it("opens the details in place, with only https links, in a new tab", async () => {
  answer(TEXT);
  const { container } = render(<PlanningPage privacy={false} />);
  const more = await screen.findByRole("button", { name: /Is the term cover enough/ });
  expect(more.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByText("Ask for two quotes", { exact: false })).toBeNull();
  fireEvent.click(more);
  expect(more.getAttribute("aria-expanded")).toBe("true");
  expect(screen.getByText("Ask for two quotes", { exact: false })).toBeTruthy();
  const links = screen.getAllByRole("link").filter((a) => a.getAttribute("target"));
  expect(links.map((a) => a.getAttribute("href"))).toEqual(["https://example.com/cover", "https://example.org/terms"]);
  for (const link of links) expect(link.getAttribute("rel")).toContain("noopener");
  expect(screen.getByText(/\[bad\]\(javascript:alert\(1\)\) or http:\/\/example.net <img src=x>/)).toBeTruthy();
  expect(container.querySelector("img")).toBeNull();
});

it("hides amounts in privacy mode", async () => {
  answer(TEXT);
  const { container } = render(<PlanningPage privacy />);
  expect(await screen.findByText("No: cover is ₹••••.")).toBeTruthy();
  expect(container.textContent).not.toMatch(/₹\s*\d/);
});

it("says when there is no file", async () => {
  answer(null);
  render(<PlanningPage privacy={false} />);
  expect(await screen.findByText(/no PLANNING.md/)).toBeTruthy();
});
