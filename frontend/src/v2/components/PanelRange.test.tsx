import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useRangedReport } from "../hooks/useRangedReport";
import { ALL_TIME, NO_DATA, YEAR } from "../testRange";
import { PanelRange, rangeText } from "./PanelRange";

const Panel = ({ name, url = "/api/x" }: { name: string; url?: string }) => {
  const report = useRangedReport<{ url: string }>(name, url, 1);
  return (
    <section aria-label={name} aria-busy={report.loading}>
      <PanelRange of={name} range={report} />
      <p>{report.data?.url ?? "nothing"}</p>
    </section>
  );
};
const panel = (name: string) => screen.getByRole("region", { name });
const pressed = (name: string) =>
  screen.getByRole("group", { name: `Date range: ${name}` }).querySelector('[aria-pressed="true"]')?.textContent;
const choose = (name: string, period: string) =>
  fireEvent.click([...panel(name).querySelectorAll("button")].find((b) => b.textContent === period)!);

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify({ url }))));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("a panel's date range", () => {
  it("starts at a year, changes only its own panel, and is remembered", async () => {
    const { unmount } = render(<><Panel name="one" /><Panel name="two" /></>);
    await waitFor(() => expect(panel("one").textContent).toContain("/api/x?period=1Y"));
    choose("one", "FY");
    expect(pressed("one")).toBe("FY");
    // The last figures stay, marked as busy, until the new ones are there.
    expect(panel("one").textContent).toContain("period=1Y");
    expect(panel("one").getAttribute("aria-busy")).toBe("true");
    await waitFor(() => expect(panel("one").textContent).toContain("period=FY"));
    expect(panel("two").textContent).toContain("period=1Y");
    unmount();
    render(<><Panel name="one" /><Panel name="two" /></>);
    expect([pressed("one"), pressed("two")]).toEqual(["FY", "1Y"]);
  });

  it("ignores a saved choice that isn't one, and never keeps another person's figures", async () => {
    localStorage.setItem("chavanni_range_one", "7W");
    const { rerender } = render(<Panel name="one" />);
    expect(pressed("one")).toBe("1Y");
    await waitFor(() => expect(panel("one").textContent).toContain("/api/x"));
    rerender(<Panel name="one" url="/api/x?pan_id=p2" />);
    expect(panel("one").textContent).toContain("nothing");
    await waitFor(() => expect(panel("one").textContent).toContain("pan_id=p2&period=1Y"));
  });

  it("says which days it covers, and from when there is data", () => {
    expect(rangeText(YEAR)).toBe("28 Dec 2025 to 28 Dec 2026");
    expect(rangeText({ ...YEAR, data_from: "2026-03-02" })).toBe(
      "28 Dec 2025 to 28 Dec 2026 · data starts 2 Mar 2026"
    );
    expect(rangeText(ALL_TIME)).toBe("10 Apr 2024 to 28 Dec 2026");
    expect(rangeText({ ...NO_DATA, start: null })).toBe("");
  });
});
