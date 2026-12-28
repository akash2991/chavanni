import { expect, it } from "vitest";
import { editEventChanges, eventFormValues } from "../../lib/eventEdit";

it("sends the tax held back only for money taken out of a fixed deposit", () => {
  const saved = eventFormValues({
    event_type: "WITHDRAWAL", trade_date: "2026-4-10", quantity: "1", price: "1", amount: "1000",
    fees: "0", tds: "100.00",
  });
  expect(editEventChanges(saved, { ...saved, tds: "90" }, "fixed_deposit")).toEqual({ tds: "90" });
  expect(editEventChanges(saved, { ...saved, tds: "100" }, "fixed_deposit")).toEqual({});
  expect(editEventChanges(saved, { ...saved, tds: "90" }, "ppf")).toEqual({});
});
