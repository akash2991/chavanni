// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SectionStrip } from "./SectionStrip";

afterEach(cleanup);

const ITEMS = [
  { value: "bank", label: "Payments" },
  { value: "recurring", label: "Recurring", count: 0 },
  { value: "cards", label: "Credit cards", count: 120, tone: "info" as const },
  { value: "reconcile", label: "Reconcile", count: 2, tone: "warning" as const, countLabel: "2 mismatches" },
];

it("marks the current page and shows what waits on the others", () => {
  const onChoose = vi.fn();
  render(<SectionStrip label="Bank pages" items={ITEMS} current="recurring" onChoose={onChoose} />);
  const strip = screen.getByRole("navigation", { name: "Bank pages" });
  const buttons = within(strip).getAllByRole("button");
  expect(buttons.map((b) => [b.textContent, b.getAttribute("aria-current")])).toEqual([
    ["Payments", null], ["Recurring", "page"], ["Credit cards99+", null], ["Reconcile2 mismatches", null],
  ]);
  expect(buttons[3].title).toBe("Reconcile — 2 mismatches");
  fireEvent.click(buttons[3]);
  expect(onChoose).toHaveBeenCalledWith("reconcile");
});

it("moves along with the arrow keys, and marks a part of a page as current, not as a page", () => {
  render(<SectionStrip label="Parts" level="inner" items={ITEMS} current="bank" onChoose={() => undefined} />);
  const buttons = screen.getAllByRole("button");
  expect(buttons[0].getAttribute("aria-current")).toBe("true");
  buttons[0].focus();
  fireEvent.keyDown(buttons[0], { key: "ArrowRight" });
  expect(document.activeElement).toBe(buttons[1]);
  fireEvent.keyDown(buttons[1], { key: "End" });
  expect(document.activeElement).toBe(buttons[3]);
  fireEvent.keyDown(buttons[3], { key: "ArrowRight" });
  expect(document.activeElement).toBe(buttons[3]);
  fireEvent.keyDown(buttons[3], { key: "Home" });
  expect(document.activeElement).toBe(buttons[0]);
});
