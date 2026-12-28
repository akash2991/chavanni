// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MissingPage } from "./MissingPage";

const TEXT = `# Still to add for Asha

## 1. Bank

| Done | Person | Why |
| --- | --- | --- |
| [ ] | Asha | **₹5,000** received |
| [x] | Ravi | Added |

- [ ] A question <img src=x>
  - A detail
- [x] An answer
`;
const answer = (text: string | null) =>
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ text }), { status: 200 })));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows what is open, and what was added when asked", async () => {
  answer(TEXT);
  const { container, rerender } = render(<MissingPage privacy={false} />);
  expect(await screen.findByRole("heading", { level: 1, name: "Still to add for Asha" })).toBeTruthy();
  expect(screen.getByText("2 still open")).toBeTruthy();
  expect(screen.getByText("₹5,000").tagName).toBe("STRONG");
  expect(screen.getByText("A question <img src=x>")).toBeTruthy();
  expect(container.querySelector("img")).toBeNull();
  expect(screen.queryByText("Ravi")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show what's added" }));
  expect(screen.getByText("Ravi")).toBeTruthy();
  expect(screen.getByText("An answer")).toBeTruthy();
  rerender(<MissingPage privacy />);
  expect(container.textContent).not.toMatch(/Asha|₹/);
});

it("says when there is no list", async () => {
  answer(null);
  render(<MissingPage privacy={false} />);
  expect(await screen.findByText(/no MISSING.md/)).toBeTruthy();
});
