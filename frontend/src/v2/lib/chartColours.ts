import type { ChartTokens } from "../../charts/theme";

type Rgb = [number, number, number];

function parse(colour: string): Rgb | null {
  const hex = /^#([\da-f]{3,4}|[\da-f]{6}|[\da-f]{8})$/i.exec(colour)?.[1];
  if (hex) {
    const full = hex.length < 6 ? [...hex].map((c) => c + c).join("") : hex;
    return [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16)) as Rgb;
  }
  const parts = /^rgba?\(([^)]+)\)$/.exec(colour)?.[1].split(",").slice(0, 3).map(Number);
  return parts?.length === 3 ? (parts as Rgb) : null;
}

/** OKLab, where a distance is about how different two colours look. */
function lab([r, g, b]: Rgb): Rgb {
  const [R, G, B] = [r, g, b].map((v) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
  const l = Math.cbrt(0.4122214708 * R + 0.5363325363 * G + 0.0514459945 * B);
  const m = Math.cbrt(0.2119034982 * R + 0.6806995451 * G + 0.1073969566 * B);
  const s = Math.cbrt(0.0883024619 * R + 0.2817188376 * G + 0.6299787005 * B);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}
const apart = (a: Rgb, b: Rgb) => Math.hypot(...a.map((v, i) => v - b[i]));
const mix = (a: Rgb, b: Rgb, share: number) => a.map((v, i) => Math.round(v + (b[i] - v) * share)) as Rgb;

/**
 * `count` colours made of the theme's own, for a chart with more parts than a theme has colours.
 * Each is the one that looks least like those before it, so neighbours are easy to tell apart.
 */
export function distinctColours({ palette, ink, surfaceRaised }: ChartTokens, count: number): string[] {
  const own = palette.map(parse).filter((c): c is Rgb => c !== null);
  const card = parse(surfaceRaised);
  const text = parse(ink);
  if (own.length === 0 || !card || !text) return Array.from({ length: count }, (_, i) => palette[i % palette.length]);
  const all = [
    ...own,
    ...own.slice(0, 6).flatMap((c) => [mix(c, card, 0.3), mix(c, text, 0.45), mix(c, card, 0.55)]),
    // Between two of the theme's colours, for a theme that is mostly greys.
    ...own.slice(0, 6).flatMap((c, i, base) => base.slice(i + 1).map((other) => mix(c, other, 0.5))),
  ].map((rgb) => ({ rgb, at: lab(rgb) }));
  const onCard = lab(card);
  const left = all.filter((c) => apart(c.at, onCard) > 0.22);
  const picked = left.splice(0, 1);
  while (picked.length < count && left.length > 0) {
    const nearest = left.map((c) => Math.min(...picked.map((p) => apart(p.at, c.at))));
    picked.push(...left.splice(nearest.indexOf(Math.max(...nearest)), 1));
  }
  return Array.from({ length: count }, (_, i) => `rgb(${(picked[i % picked.length] ?? all[0]).rgb.join(", ")})`);
}
