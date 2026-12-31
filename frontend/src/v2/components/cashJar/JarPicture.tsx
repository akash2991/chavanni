import React, { useId } from "react";
import type { components } from "../../../api/schema";
import { cx } from "../../../components/ui";
import { screenText } from "../../../lib/privacy";
import { count } from "../bank/bankText";
import { ShortMoney } from "../money/ShortMoney";
import { aboveJar, besideJar, ribbon, sum, thick, turn } from "./shape";

export type Jar = components["schemas"]["CashJarResponse"];
type Flow = Jar["flows_in"][number];
type Way = "in" | "out";

interface Stream {
  key: string;
  name: string;
  amount: number;
  value: string;
  note: string;
  /** Null for what nobody has explained yet. */
  flow: Flow | null;
}

const ROOM = 230;
const LEAST = 52;
const TRUNK = 104;
const ROW = 52;

const streamsOf = (flows: Flow[], way: Way, unknown: { way: Way; value: string } | null, wide: boolean): Stream[] => [
  ...flows.map((f) => ({
    key: f.name, name: f.name, amount: Number(f.amount), value: f.amount,
    note: f.things > 1 ? count(f.things, "small one") : f.entries.length > 1 ? count(f.entries.length, "entry", "entries") : "",
    flow: f,
  })),
  ...(unknown?.way === way
    ? [{
        key: "unknown", name: way === "in" ? "Unknown source" : "Unknown use", amount: Number(unknown.value),
        value: unknown.value, note: wide ? "To sort out · everyone, all years" : "To sort out", flow: null,
      }]
    : []),
];

const colour = (way: Way) => (way === "in" ? "fill-chart-1" : "fill-chart-2");

/** One stream. What isn't known is dashed and hatched, so it differs by more than its colour. */
const Path: React.FC<{ d: string; way: Way; stream: Stream; faded: boolean; hatch: string }> = ({ d, way, stream, faded, hatch }) => (
  <path
    d={d}
    vectorEffect="non-scaling-stroke"
    className={cx(
      "motion-fade",
      stream.flow ? `${colour(way)} stroke-surface` : "stroke-ink-muted",
      faded ? "opacity-20" : stream.flow ? "opacity-75" : ""
    )}
    fill={stream.flow ? undefined : `url(#${hatch})`}
    strokeDasharray={stream.flow ? undefined : "4 3"}
  />
);

const Hatch: React.FC<{ id: string }> = ({ id }) => (
  <defs>
    <pattern id={id} width="6" height="6" patternUnits="userSpaceOnUse">
      <path d="M0,6 L6,0" className="stroke-rule-strong" strokeWidth="1" />
    </pattern>
  </defs>
);

const Label: React.FC<{
  name: string;
  value: string;
  note: string;
  align: string;
  chosen: boolean;
  privacy: boolean;
  /** Without it there is nothing to show in the list. */
  onPress?: () => void;
}> = ({ name, value, note, align, chosen, privacy, onPress }) => {
  const text = (
    <>
      <span className="block max-w-full truncate font-semibold">{screenText(name, privacy)}</span>
      <span className="block text-ink-muted tabular-nums">
        <ShortMoney value={value} privacy={privacy} />
        {note && ` · ${note}`}
      </span>
    </>
  );
  return onPress ? (
    <button
      type="button"
      aria-pressed={chosen}
      className={cx("max-w-full cursor-pointer rounded-field px-2 py-1 hover:bg-surface-hover", align, chosen && "bg-surface-hover")}
      onClick={onPress}
    >
      {text}
    </button>
  ) : (
    <div className="max-w-full px-2 py-1">{text}</div>
  );
};

const LEFT = "items-start text-left";
const RIGHT = "items-end text-right";

/** Cash that went from one thing straight to another: each on a band of its own, past the jar. */
const Direct: React.FC<{
  jar: Jar;
  all: number;
  /** How thick all of it would be. */
  room: number;
  wide: boolean;
  privacy: boolean;
  isChosen: (way: Way, name: string) => boolean;
  faded: (source: string, use: string) => boolean;
  onPress: (way: Way, name: string) => void;
}> = ({ jar, all, room, wide, privacy, isChosen, faded, onPress }) =>
  jar.flows_direct.length === 0 ? null : (
    <div className="pt-3">
      <h2 className="px-2 text-center text-sm font-semibold">
        Direct <span className="text-md tabular-nums"><ShortMoney reach value={jar.direct} privacy={privacy} /></span>
      </h2>
      <ul aria-label="Direct, not through the jar" className="list-none">
        {jar.flows_direct.map((f) => {
          const size = thick(Number(f.amount), all, room);
          const end = (way: Way, name: string, align: string) => (
            <div className={cx("flex min-w-0 flex-col justify-center text-sm", align)}>
              <Label
                name={name} value={f.amount} note="direct" align={align} privacy={privacy}
                chosen={isChosen(way, name)} onPress={() => onPress(way, name)}
              />
            </div>
          );
          const band = (
            <div
              aria-hidden
              style={{ height: size }}
              className={cx(
                "motion-fade bg-linear-to-r from-chart-1 to-chart-2", faded(f.source, f.use) ? "opacity-20" : "opacity-75"
              )}
            />
          );
          return wide ? (
            <li
              key={`${f.source} ${f.use}`}
              style={{ minHeight: Math.max(LEAST, size + 12) }}
              className="grid grid-cols-[minmax(0,14rem)_minmax(3rem,1fr)_minmax(0,14rem)] items-center"
            >
              {end("in", f.source, RIGHT)}{band}{end("out", f.use, LEFT)}
            </li>
          ) : (
            <li key={`${f.source} ${f.use}`} className="pb-2">
              <div className="grid grid-cols-2">{end("in", f.source, LEFT)}{end("out", f.use, RIGHT)}</div>
              {band}
            </li>
          );
        })}
      </ul>
    </div>
  );

/** The jar itself, as full as the part of the cash that is still there. */
const Glass: React.FC<{ part: number; children: React.ReactNode }> = ({ part, children }) => {
  const clip = useId();
  const level = 236 - 196 * Math.min(1, Math.max(0, part));
  return (
    <div className="relative h-64 w-52 shrink-0">
      <svg aria-hidden viewBox="0 0 208 256" className="absolute inset-0 size-full">
        <clipPath id={clip}>
          <path d="M44,28 H164 C164,44 196,44 196,70 V216 Q196,244 168,244 H40 Q12,244 12,216 V70 C12,44 44,44 44,28 Z" />
        </clipPath>
        <g clipPath={`url(#${clip})`}>
          <rect width="208" height="256" className="fill-surface-raised" />
          {part > 0 && <rect y={level} width="208" height={256 - level} className="fill-chart-1 opacity-25" />}
          {part > 0 && <rect y={level} width="208" height="2" className="fill-chart-1" />}
        </g>
        <path
          d="M44,28 C44,44 12,44 12,70 V216 Q12,244 40,244 H168 Q196,244 196,216 V70 C196,44 164,44 164,28"
          className="fill-none stroke-ink-muted" strokeWidth="2.5" strokeLinecap="round"
        />
        <rect x="38" y="16" width="132" height="12" rx="6" className="fill-surface-raised stroke-ink-muted" strokeWidth="2.5" />
      </svg>
      <div className="absolute inset-x-5 top-16 bottom-6 flex flex-col items-center justify-center gap-1 text-center">
        {children}
      </div>
    </div>
  );
};

/** Cash in from one side, the jar, and cash out on the other. On a phone they are above and below it. What went directly is below. */
export const JarPicture: React.FC<{
  jar: Jar;
  /** Whether only a person's or some days' streams are shown. */
  filtered: boolean;
  privacy: boolean;
  chosen: { way: Way; name: string } | null;
  onChoose: (chosen: { way: Way; name: string; entries: string[] } | null) => void;
  /** What the jar says. */
  children: React.ReactNode;
}> = ({ jar, filtered, privacy, chosen, onChoose, children }) => {
  const id = useId();
  const missing = Number(jar.missing);
  const unknown = jar.counted && missing !== 0
    ? { way: (missing > 0 ? "in" : "out") as Way, value: jar.missing.replace("-", "") } : null;
  const came = streamsOf(jar.flows_in, "in", unknown, filtered);
  const went = streamsOf(jar.flows_out, "out", unknown, filtered);
  // What went directly is drawn to the same scale.
  const pool = Math.max(sum(came), sum(went));
  const all = pool + Number(jar.direct);
  const left = besideJar(came, all, ROOM - 40, LEAST);
  const right = besideJar(went, all, ROOM - 40, LEAST);
  const height = Math.max(left.height, right.height, 280);
  const sides = [
    { way: "in" as Way, streams: came, ...left, off: (height - left.height) / 2 },
    { way: "out" as Way, streams: went, ...right, off: (height - right.height) / 2 },
  ];
  const isChosen = (way: Way, name: string) => chosen?.way === way && chosen.name === name;
  const faded = (way: Way, s: Stream) => chosen !== null && !(s.flow && isChosen(way, s.name));
  // One thing can have a part through the jar and a part that went directly.
  const press = (way: Way, name: string) =>
    onChoose(
      isChosen(way, name)
        ? null
        : {
            way, name,
            entries: [
              ...(way === "in" ? jar.flows_in : jar.flows_out).filter((f) => f.name === name),
              ...jar.flows_direct.filter((f) => (way === "in" ? f.source : f.use) === name),
            ].flatMap((f) => f.entries),
          }
    );
  const label = (way: Way, align: string, heightOf: (i: number) => number) => (s: Stream, i: number) => (
    <li key={s.key} style={{ height: heightOf(i) }} className={`flex min-w-0 flex-col justify-center text-sm ${align}`}>
      <Label
        name={s.name} value={s.value} note={s.note} align={align} privacy={privacy}
        chosen={s.flow !== null && isChosen(way, s.name)} onPress={s.flow ? () => press(way, s.name) : undefined}
      />
    </li>
  );
  const direct = (wide: boolean) => (
    <Direct
      jar={jar} all={all} room={wide ? ROOM - 40 : TRUNK} wide={wide} privacy={privacy} isChosen={isChosen}
      faded={(source, use) => chosen !== null && !isChosen("in", source) && !isChosen("out", use)} onPress={press}
    />
  );
  // The unknown part of what came in isn't cash that was seen, so the jar's level is of all of it.
  const glass = <Glass part={pool > 0 ? Number(jar.balance) / pool : 0}>{children}</Glass>;
  const heading = (way: Way) => (
    <h2 className="flex flex-wrap items-baseline gap-x-2 px-2 text-sm font-semibold">
      {way === "in" ? "Cash in" : "Cash out"}
      <span className="text-md tabular-nums">
        <ShortMoney reach value={way === "in" ? jar.came : jar.went} privacy={privacy} />
      </span>
    </h2>
  );
  const list = "min-w-0 list-none";
  return (
    <>
      <div className="hidden lg:block" data-testid="jar-wide">
        <div className="flex justify-between">{heading("in")}{heading("out")}</div>
        <div className="grid grid-cols-[minmax(0,14rem)_minmax(3rem,1fr)_auto_minmax(3rem,1fr)_minmax(0,14rem)] items-center">
          {sides.map(({ way, streams, bands, rows, off, across }) => {
            const start = (height - across) / 2 + 14;
            const drawing = (
              <svg key={`${way}-svg`} aria-hidden viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" style={{ height }} className="w-full">
                <Hatch id={`${id}-${way}`} />
                {bands.map((b, i) => {
                  const [far, near] = [off + b.row - b.size / 2, start + b.at];
                  return (
                    <Path
                      key={streams[i].key} way={way} stream={streams[i]} faded={faded(way, streams[i])} hatch={`${id}-${way}`}
                      d={way === "in" ? ribbon(far, near, b.size) : ribbon(near, far, b.size)}
                    />
                  );
                })}
              </svg>
            );
            const names = (
              <ul key={`${way}-names`} aria-label={way === "in" ? "Cash in" : "Cash out"} className={list}>
                {streams.map(label(way, way === "in" ? RIGHT : LEFT, (i) => rows[i]))}
              </ul>
            );
            return way === "in" ? [names, drawing, <div key="jar" className="-mx-3">{glass}</div>] : [drawing, names];
          })}
        </div>
        {direct(true)}
      </div>
      <div className="space-y-1 lg:hidden" data-testid="jar-narrow">
        {sides.map(({ way, streams }) => {
          const tall = Math.max(streams.length * ROW, 1);
          // Going out is the same picture upside down, so its last row is the first one drawn.
          const shown = way === "in" ? streams : [...streams].reverse();
          const bands = aboveJar(shown, all, TRUNK, ROW);
          return (
            <React.Fragment key={way}>
              {way === "out" && <div className="flex justify-end pr-1"><div className="-my-1">{glass}</div></div>}
              {way === "in" && heading(way)}
              <div className="flex items-start">
                <ul aria-label={way === "in" ? "Cash in" : "Cash out"} className={`${list} flex-1`}>
                  {streams.map(label(way, LEFT, () => ROW))}
                </ul>
                <svg
                  aria-hidden width={TRUNK} height={tall} viewBox={`0 0 ${TRUNK} ${tall}`}
                  className={cx("mr-14 shrink-0", way === "out" && "-scale-y-100")}
                >
                  <Hatch id={`${id}-${way}-narrow`} />
                  {bands.map((b, i) => (
                    <Path
                      key={shown[i].key} way={way} stream={shown[i]} faded={faded(way, shown[i])}
                      hatch={`${id}-${way}-narrow`} d={turn(b, tall)}
                    />
                  ))}
                </svg>
              </div>
              {way === "out" && heading(way)}
            </React.Fragment>
          );
        })}
        {direct(false)}
      </div>
    </>
  );
};
