/** Where each stream of the jar's picture runs. Sizes are in pixels. */

export interface Stream {
  amount: number;
}

export interface Band {
  /** Its thickness, and the middle of its row. */
  size: number;
  row: number;
  /** Where it starts across the jar's side, or across the trunk. */
  at: number;
}

/** Thin ones still show, but only a stream with an amount does. */
export const thick = (amount: number, all: number, room: number) =>
  amount > 0 && all > 0 ? Math.max(2, (amount / all) * room) : 0;

export const sum = (streams: Stream[]) => streams.reduce((all, s) => all + s.amount, 0);

/** Side by side: every stream has a row, as tall as it is thick, and they meet along the jar's side. */
export function besideJar(streams: Stream[], all: number, room: number, least: number) {
  const sizes = streams.map((s) => thick(s.amount, all, room));
  const rows = sizes.map((size) => Math.max(least, size + 12));
  let top = 0;
  let at = 0;
  const bands = sizes.map((size, i): Band => {
    const band = { size, row: top + rows[i] / 2, at };
    top += rows[i];
    at += size;
    return band;
  });
  return { bands, rows, height: top, across: at };
}

/** A ribbon from one side to the other, in a drawing 100 wide. */
export const ribbon = (from: number, to: number, size: number) =>
  `M0,${from} C50,${from} 50,${to} 100,${to} L100,${to + size} C50,${to + size} 50,${from + size} 0,${from + size} Z`;

/** Above the jar on a phone: rows of one height, each turning down into its own lane of the trunk at the right. */
export function aboveJar(streams: Stream[], all: number, trunk: number, row: number): Band[] {
  let taken = 0;
  return streams.map((s, i) => {
    const size = thick(s.amount, all, trunk);
    taken += size;
    return { size, row: row * (i + 0.5), at: trunk - taken };
  });
}

export function turn({ size, row, at }: Band, height: number): string {
  const [top, low, end] = [row - size / 2, row + size / 2, at + size];
  const inner = Math.min(8, at);
  const outer = Math.min(inner + size, end);
  return [
    `M0,${top} L${end - outer},${top} Q${end},${top} ${end},${top + outer} L${end},${height} L${at},${height}`,
    `L${at},${low + inner} Q${at},${low} ${at - inner},${low} L0,${low} Z`,
  ].join(" ");
}
