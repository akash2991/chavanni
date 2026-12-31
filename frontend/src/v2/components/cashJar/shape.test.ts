import { expect, it } from "vitest";
import { aboveJar, besideJar } from "./shape";

const streams = [{ amount: 600 }, { amount: 300 }, { amount: 100 }];

it("draws every stream as thick as its amount, side by side at the jar", () => {
  const { bands, rows, height, across } = besideJar(streams, 1000, 200, 40);
  expect(bands.map((b) => b.size)).toEqual([120, 60, 20]);
  expect(bands.map((b) => b.at)).toEqual([0, 120, 180]);
  expect(rows).toEqual([132, 72, 40]);
  expect([height, across]).toEqual([244, 200]);
});

it("gives each a lane of its own above the jar, the first one outermost", () => {
  expect(aboveJar(streams, 1000, 100, 50)).toEqual([
    { size: 60, row: 25, at: 40 }, { size: 30, row: 75, at: 10 }, { size: 10, row: 125, at: 0 },
  ]);
});

it("keeps a small amount in sight, but draws nothing for none", () => {
  expect(besideJar([{ amount: 1 }, { amount: 0 }], 100000, 200, 40).bands.map((b) => b.size)).toEqual([2, 0]);
});
