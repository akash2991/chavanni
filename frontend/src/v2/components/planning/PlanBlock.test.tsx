// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { forgetAnswers } from "../../lib/answers";
import { forgetTodo } from "../../lib/todoStore";
import { PlanBlock } from "./PlanBlock";
import { PlanReview } from "./PlanReview";

const TEXT = `## Recommendations
| Do | Who | By | Page |
| --- | --- | --- | --- |
| Sell the silver coins | Ravi | 2027-01-01 | metals |
| Weigh the bangles | | when there is time | metals |
| [x] Buy a locker | Asha | 2026-11-01 | metals |
| Pay advance tax | Asha | 2027-03-15 | tax |

## Gold and silver
Page: metals

### How much gold is enough?
Status: Needs Ravi
**About a tenth: ₹5,00,000.**

The long part with [a link](https://example.com/gold).

Next: Decide by March

### Old or new regime?
Page: tax
Status: For the CA
**Ask once Form 16 is in.**
`;
const answer = (body: object | null) => {
  const get = vi.fn(async (url: string) => (url === "/api/todo" ? new Response(JSON.stringify({ today: "2027-01-01", rows: [] }), { status: 200 }) : body ? new Response(JSON.stringify(body), { status: 200 }) : new Response("no", { status: 500 })));
  vi.stubGlobal("fetch", get);
  return get;
};
afterEach(() => {
  cleanup();
  forgetAnswers();
  forgetTodo();
  vi.unstubAllGlobals();
});

it("shows one place's steps still to do and keeps its questions behind one row", async () => {
  answer({ text: TEXT, today: "2027-01-01" });
  render(<PlanBlock place="metals" privacy={false} />);
  const part = await screen.findByRole("region", { name: "To do and answers" });
  // One slim row at first: the next step and how long is left. The list opens.
  expect(within(part).queryAllByRole("listitem")).toHaveLength(0);
  expect(part.textContent).toContain("Due todaySell the silver coins");
  fireEvent.click(within(part).getByRole("button", { name: "2 to do" }));
  expect(within(within(part).getByRole("list", { name: "To do" })).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "Due todayBy 1 JanSell the silver coinsWho: Ravi",
    "By when there is timeWeigh the bangles",
  ]);
  const opener = screen.getByRole("button", { name: "Questions and answers (1)" });
  expect(opener.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByText("How much gold is enough?")).toBeNull();
  fireEvent.click(opener);
  expect(opener.getAttribute("aria-expanded")).toBe("true");
  expect(screen.getByRole("heading", { level: 3, name: "How much gold is enough?" })).toBeTruthy();
  expect(screen.getByText("About a tenth: ₹5,00,000.")).toBeTruthy();
  expect(screen.queryByText("Old or new regime?")).toBeNull();
  expect(screen.queryByText("Decide by March", { exact: false })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /How much gold is enough/ }));
  expect(screen.getByText("Decide by March", { exact: false })).toBeTruthy();
  expect(screen.getByRole("link", { name: /a link/ }).getAttribute("href")).toBe("https://example.com/gold");
});

it("hides amounts in privacy mode", async () => {
  answer({ text: TEXT, today: "2027-01-01" });
  render(<PlanBlock place="metals" privacy />);
  fireEvent.click(await screen.findByRole("button", { name: "Questions and answers (1)" }));
  expect(screen.getByText("About a tenth: ₹••••.")).toBeTruthy();
});

it("reads the file once for the pages that follow", async () => {
  const get = answer({ text: TEXT, today: "2027-01-01" });
  const first = render(<PlanBlock place="metals" privacy={false} />);
  await screen.findByText("Sell the silver coins");
  first.unmount();
  render(<PlanBlock place="tax" privacy={false} />);
  // At once, from the first answer.
  expect(screen.getByText("Pay advance tax")).toBeTruthy();
  expect(screen.getByText("73 days left")).toBeTruthy();
  expect(get.mock.calls.filter(([url]) => url === "/api/planning")).toHaveLength(1);
});

it.each([
  ["a place with nothing", { text: TEXT, today: "2027-01-01" }],
  ["no file", { text: null, today: "2027-01-01" }],
  ["a failure", null],
])("shows nothing for %s", async (_name, body) => {
  const get = answer(body);
  const { container } = render(<PlanBlock place="loans" privacy={false} />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  await new Promise((done) => setTimeout(done, 0));
  expect(container.innerHTML).toBe("");
});

it("opens the Review tab instead where a page has one, which shows the first answer open", async () => {
  answer({ text: TEXT, today: "2027-01-01" });
  const onReview = vi.fn();
  const { unmount } = render(<PlanBlock place="metals" privacy={false} onReview={onReview} />);
  const opener = await screen.findByRole("button", { name: "Questions and answers (1)" });
  fireEvent.click(opener);
  expect(onReview).toHaveBeenCalledOnce();
  expect(opener.getAttribute("aria-expanded")).toBeNull();
  expect(screen.queryByText("How much gold is enough?")).toBeNull();
  unmount();
  render(<PlanReview place="metals" privacy={false} />);
  expect(await screen.findByText("How much gold is enough?")).toBeTruthy();
  expect(screen.getByText("Decide by March", { exact: false })).toBeTruthy();
});
