import { expect, it } from "vitest";
import { entryBadge, entryOf, MENU, NAV_TABS, pageAt, pageName, PHONE_FIRST } from "./menu";

it("has ten entries, To do first, and every page under exactly one", () => {
  expect(MENU.map((entry) => entry.label)).toEqual([
    "To do", "Summary", "Investments", "Bank", "Loans", "Insurance", "Tax", "Answers", "Files", "Settings",
  ]);
  expect(NAV_TABS).toHaveLength(17);
  expect(new Set(NAV_TABS).size).toBe(17);
  for (const entry of MENU) if (entry.tabs) expect(entry.tabs[0].id).toBe(entry.id);
  expect(MENU.filter((entry) => PHONE_FIRST.includes(entry.id)).map((entry) => entry.shortLabel)).toEqual([
    "To do", "Summary", "Invest", "Bank",
  ]);
});

it("knows the entry and the name of each page", () => {
  expect(entryOf("recurring").label).toBe("Bank");
  expect(entryOf("cards").label).toBe("Loans");
  expect(entryOf("overlap").label).toBe("Investments");
  expect(entryOf("inbox").label).toBe("Files");
  expect(entryOf("tax").tabs).toBeUndefined();
  expect(["recurring", "bank", "holdings", "files", "planning", "todo", "health"].map((tab) => pageName(tab as never))).toEqual([
    "Recurring", "Bank", "Holdings", "Import & export", "Answers", "To do", "Quality",
  ]);
});

it("opens every old address", () => {
  for (const tab of NAV_TABS) expect(pageAt(tab)).toBe(tab);
  expect(pageAt("attention")).toBe("todo");
  expect(pageAt("overlap")).toBe("overlap");
  expect(pageAt("")).toBeNull();
  expect(pageAt("nowhere")).toBeNull();
});

it("adds up what waits on the pages of an entry", () => {
  const bank = entryOf("bank");
  expect(entryBadge(bank, {})).toBeUndefined();
  expect(entryBadge(bank, { reconcile: { count: 2, tone: "warning", label: "2 mismatches" } })).toEqual({
    count: 2, tone: "warning", label: "2 mismatches",
  });
  expect(entryBadge(bank, { reconcile: { count: 2, tone: "info" }, recurring: { count: 3, tone: "warning" }, tax: { count: 9, tone: "warning" } })).toEqual({
    count: 5, tone: "warning",
  });
  expect(entryBadge(entryOf("files"), { inbox: { count: 4, tone: "info" }, missing: { count: 0, tone: "warning" } })).toEqual({
    count: 4, tone: "info",
  });
});
