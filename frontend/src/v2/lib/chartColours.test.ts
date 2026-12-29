import { describe, expect, it } from "vitest";
import type { ChartTokens } from "../../charts/theme";
import { distinctColours } from "./chartColours";

const theme = (palette: string[], surfaceRaised: string, ink: string) => ({ palette, surfaceRaised, ink }) as ChartTokens;
// Glaze, the theme with the most greys, light and dark.
const GREYS = [
  theme(["#373737", "#8a8a8a", "#2c9a59", "#b8750a", "#e35e49", "#5f5f5f"], "#ffffff", "#1c1c1ce6"),
  theme(["#f4f4f3", "#8f8f8e", "#3fbf75", "#f0a531", "#ec6f5a", "#bdbdbc"], "rgba(30, 30, 30, 1)", "#f4f4f3"),
];

describe("distinctColours", () => {
  it("starts with the theme's first colour and gives 25 different ones, none of them the card's", () => {
    for (const tokens of GREYS) {
      const colours = distinctColours(tokens, 25);
      expect(new Set(colours).size).toBe(25);
      const channels = colours.map((c) => c.match(/\d+/g)!.map(Number));
      // Neighbours are the ones that have to be told apart.
      channels.slice(1).forEach((c, i) => {
        expect(Math.max(...c.map((v, at) => Math.abs(v - channels[i][at])))).toBeGreaterThan(25);
      });
    }
    expect(distinctColours(GREYS[0], 1)).toEqual(["rgb(55, 55, 55)"]);
  });

  it("goes round the theme's own colours when one can't be read", () => {
    expect(distinctColours(theme(["oklch(1 0 0)", "x"], "", ""), 3)).toEqual(["oklch(1 0 0)", "x", "oklch(1 0 0)"]);
  });
});
