import { describe, expect, it } from "vitest";
import { bands, partLines, segments, shortFund, taxByPerson, thickness, type Fund, type Part, type Step } from "./fundMoves";

const YEAR = { year_end: "2027-03-31", next_year_start: "2027-04-01" };

const part = (over: Partial<Part>): Part => ({
  pan_id: "p1", label: "Asha", value: "30000.00", free_value: "20000.00", gain: "10000.00", waits: [], missing: null, when: "this_year", ...over,
});
const lock = { reason: "lock" as const, first: "2028-02-10", last: "2028-02-10", value: "10000.00" };
const step = (when: Step["when"], tax: string | null, income: "unknown" | "amount", rebate: string | null = null): Step => ({
  when,
  people: [{ pan_id: "p1", label: "Asha", value: "20000.00", gain: "10000.00", tax, missing: null, loss_used: null, income, rebate_tax: rebate, note: null, funds: [] }],
});

describe("a fund's name", () => {
  it("leaves out the plan and option", () => {
    expect(shortFund("Sample Large Cap Fund - Direct Plan - Growth")).toBe("Sample Large Cap Fund");
    expect(shortFund("Sample ELSS Tax Saver Fund (Direct) Growth")).toBe("Sample ELSS Tax Saver Fund");
    expect(shortFund("Direct")).toBe("Direct");
  });
});

describe("what a person's units do", () => {
  it("says when each part is free, with the year", () => {
    const lines = partLines(part({ waits: [lock] }), YEAR, () => undefined);
    expect(lines.map((l) => [l.state, l.value, l.text])).toEqual([
      ["this_year", "20000.00", "Free now before 31 Mar 2027"],
      ["waits", "10000.00", "Free on 10 Feb 2028"],
    ]);
  });

  it("never calls a gain tax-free while the rebate line isn't checked", () => {
    const words = (steps: Step[], when: Part["when"] = "this_year") => partLines(part({ when }), YEAR, (w) => taxByPerson(steps)("p1", w))[0].text;
    expect(words([step("this_year", "0.00", "unknown")])).toBe("Free now, no gains tax before 31 Mar 2027");
    expect(words([step("this_year", "0.00", "amount", "0")])).toBe("Free now, tax-free before 31 Mar 2027");
    expect(words([step("this_year", "0.00", "amount", "52000")])).toBe("Free now, with tax before 31 Mar 2027");
    expect(words([step("this_year", null, "unknown")])).toBe("Free now, tax — before 31 Mar 2027");
    expect(words([step("next_year", "0.00", "amount", "0")], "next_year")).toBe("Free now, tax-free from 1 Apr 2027");
  });

  it("shows what is missing, and one line without its amount", () => {
    expect(partLines(part({ value: null, free_value: null, when: null, missing: "The price isn't known." }), YEAR, () => undefined)).toEqual([
      { state: "missing", text: "— The price isn't known.", value: null },
    ]);
    expect(partLines(part({ when: "stays" }), YEAR, () => undefined)).toEqual([{ state: "stays", text: "Stays", value: null }]);
    expect(partLines(part({ when: null }), YEAR, () => undefined)).toEqual([{ state: "open", text: "Free now", value: null }]);
  });
});

describe("the bands", () => {
  const fund = (parts: Part[]): Fund => ({ parts } as Fund);

  it("add up a fund's money by what it does", () => {
    const found = segments(fund([part({ waits: [lock] }), part({ pan_id: "p2", when: "next_year" }), part({ pan_id: "p3", when: "stays" })]));
    expect(found).toEqual([
      { state: "this_year", value: 20000 }, { state: "next_year", value: 20000 }, { state: "waits", value: 10000 }, { state: "stays", value: 30000 },
    ]);
    // Without a figure for what is free, the whole value is drawn as waiting; without a value, nothing is drawn.
    expect(segments(fund([part({ free_value: null })]))).toEqual([{ state: "waits", value: 30000 }]);
    expect(segments(fund([part({ value: null, free_value: null })]))).toEqual([]);
  });

  it("are as thick as the money and arrive one under the other", () => {
    expect([thickness(50000, 0.001), thickness(10, 0.001)]).toEqual([50, 2]);
    const drawn = bands(
      [
        { id: 1, box: { top: 0, height: 40 }, parts: [{ state: "this_year", size: 10 }, { state: "waits", size: 10 }] },
        { id: 2, box: { top: 60, height: 40 }, parts: [{ state: "open", size: 20 }] },
      ],
      { top: 0, height: 100 },
      80
    );
    expect(drawn.map((b) => b.key)).toEqual(["1:this_year", "1:waits", "2:open"]);
    // From the middle of each box, 10 to 20, 20 to 30 and 70 to 90, to 30 to 70 in the box they go to.
    expect(drawn.map((b) => b.d)).toEqual([
      "M0 10C40 10 40 30 80 30V40C40 40 40 20 0 20Z",
      "M0 20C40 20 40 40 80 40V50C40 50 40 30 0 30Z",
      "M0 70C40 70 40 50 80 50V70C40 70 40 90 0 90Z",
    ]);
  });
});
