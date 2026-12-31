import { expect, it } from "vitest";
import { heldFor } from "./heldFor";

it.each([
  [0, "0 days"], [1, "1 day"], [44, "44 days"], [91, "3 m"], [364, "11 m"], [365, "1 y"], [567, "1 y 7 m"], [730, "2 y"], [2190, "6 y"],
])("%i days", (days, text) => expect(heldFor(days)).toBe(text));
