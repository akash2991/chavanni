// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { forgetAnswers } from "../lib/answers";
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

it("shows what to do first, then one category of questions with their short answers", async () => {
  answer(TEXT);
  render(<PlanningPage privacy={false} />);
  expect(await screen.findByRole("heading", { level: 1, name: "Planning for Asha" })).toBeTruthy();
  expect(screen.getByText("Updated 2027-01-01")).toBeTruthy();
  expect(screen.getByText("1 of 2 to do")).toBeTruthy();
  const steps = screen.getAllByRole("list")[0];
  expect(within(steps).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "☑DoneWrite a willWho: AshaBy 2027-02-01Nothing is written down",
    "☐To doRaise the term coverWho: RaviBy 2027-03-31Cover is ₹50,00,000",
  ]);
  expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["Insurance2", "Tax1", "All3"]);
  expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
    "Is the term cover enough?", "Is the health cover enough?",
  ]);
  expect(screen.getByText("No: cover is ₹50,00,000.")).toBeTruthy();
  expect(screen.getByText("Needs Asha").textContent).toBe("Status: Needs Asha");
  expect(screen.getByText("Ask for two quotes", { exact: false })).toBeTruthy();
});

it("opens the details in place, with only https links, in a new tab", async () => {
  answer(TEXT);
  const { container } = render(<PlanningPage privacy={false} />);
  const more = await screen.findByRole("button", { name: "Details and sources" });
  expect(more.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByRole("link")).toBeNull();
  fireEvent.click(more);
  expect(more.getAttribute("aria-expanded")).toBe("true");
  const links = screen.getAllByRole("link");
  expect(links.map((a) => a.getAttribute("href"))).toEqual(["https://example.com/cover", "https://example.org/terms"]);
  for (const link of links) {
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
  }
  expect(screen.getByText(/\[bad\]\(javascript:alert\(1\)\) or http:\/\/example.net <img src=x>/)).toBeTruthy();
  expect(container.querySelector("img")).toBeNull();
});

it("switches category and keeps only what needs an answer", async () => {
  answer(TEXT);
  render(<PlanningPage privacy={false} />);
  fireEvent.click(await screen.findByRole("tab", { name: /Tax/ }));
  expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Old or new regime?"]);
  const only = screen.getByRole("button", { name: "Needs an answer (1)" });
  fireEvent.click(only);
  expect(only.getAttribute("aria-pressed")).toBe("true");
  expect(screen.queryByRole("heading", { level: 3 })).toBeNull();
  expect(screen.getByRole("status").textContent).toMatch(/needs an answer/);
  fireEvent.click(screen.getByRole("tab", { name: /All/ }));
  expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Is the term cover enough?"]);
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
