import React, { useEffect, useId, useRef, useState } from "react";
import { cx } from "../../../components/ui";
import { ChevronDown, ChevronRight } from "../../../components/ui/icons";
import type { Question, StatusKind } from "../../lib/planning";
import { Part, Words } from "../PlainMarkdown";

type Mark = StatusKind | "none";

const COLOUR: Record<Mark, string> = {
  answered: "text-gain", partly: "text-highlight", needs: "text-warning", ca: "text-accent", adviser: "text-accent",
  other: "text-ink-muted", none: "text-ink-muted",
};

/** The status as a shape, so it is told apart without colour: full, half, empty, handed on, unknown. */
const Shape: React.FC<{ kind: Mark }> = ({ kind }) => (
  <svg viewBox="0 0 16 16" aria-hidden className="size-4 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.5">
    {kind === "answered" && (
      <>
        <circle cx="8" cy="8" r="6.25" fill="currentColor" />
        <path d="M5 8.2l2 2 4-4.2" stroke="var(--color-surface-raised, #fff)" strokeLinecap="round" strokeLinejoin="round" />
      </>
    )}
    {kind === "partly" && (
      <>
        <circle cx="8" cy="8" r="6.25" />
        <path d="M8 1.75a6.25 6.25 0 0 0 0 12.5z" fill="currentColor" stroke="none" />
      </>
    )}
    {kind === "needs" && (
      <>
        <circle cx="8" cy="8" r="6.25" />
        <path d="M8 4.5v4M8 11v.5" strokeLinecap="round" />
      </>
    )}
    {(kind === "ca" || kind === "adviser") && (
      <>
        <circle cx="8" cy="8" r="6.25" />
        <path d="M5 8h6M8.5 5.5L11 8l-2.5 2.5" strokeLinecap="round" strokeLinejoin="round" />
      </>
    )}
    {(kind === "other" || kind === "none") && <circle cx="8" cy="8" r="6.25" strokeDasharray="2.5 2.5" />}
  </svg>
);

/** The word beside the shape: short for the statuses we know, as written for the rest. */
export function statusWord(asked: Question): string {
  const kind = asked.status?.kind;
  if (kind === "answered") return "Answered";
  if (kind === "partly") return "Partly";
  return asked.status?.text ?? "No status";
}

/**
 * One question: its status as a shape, a colour and a word, the question, and the short answer in a line
 * or two. A click opens the whole answer, the next step and the sources in place.
 */
export const QuestionRow: React.FC<{
  asked: Question;
  /** Open, and scrolled to. */
  startOpen?: boolean;
  /** Open where it is. */
  unfolded?: boolean;
}> = ({ asked, startOpen = false, unfolded = false }) => {
  const [open, setOpen] = useState(startOpen || unfolded);
  const id = useId();
  const row = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (startOpen) row.current?.scrollIntoView?.({ block: "center" });
  }, [startOpen]);
  const kind: Mark = asked.status?.kind ?? "none";
  const more = asked.details.length > 0 || asked.next !== null || asked.unknownPlaces.length > 0;
  return (
    <li ref={row}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={`${id}-d`}
        onClick={() => setOpen((was) => !was)}
        className="flex w-full flex-wrap items-start gap-x-3 gap-y-0.5 px-3 py-2 text-left sm:flex-nowrap"
      >
        <span className={cx("flex shrink-0 items-center gap-1.5 pt-0.5 text-xs font-semibold sm:w-36", COLOUR[kind])}>
          <Shape kind={kind} />
          <span><span className="sr-only">Status: </span>{statusWord(asked)}</span>
        </span>
        <span className="min-w-0 flex-1 basis-full sm:basis-0">
          <span role="heading" aria-level={3} className="block text-base font-semibold">{asked.title}</span>
          {asked.short && (
            <span className={cx("block max-w-4xl text-sm text-ink-muted", !open && "line-clamp-2")}><Words text={asked.short} /></span>
          )}
        </span>
        {more && (
          <span className="hidden pt-1 text-ink-muted sm:block [&_svg]:size-4">
            {open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
          </span>
        )}
      </button>
      <div id={`${id}-d`} hidden={!open} className="max-w-4xl space-y-2 px-3 pb-3 sm:ml-39">
        {open && (
          <>
            {asked.next && (
              <p className="text-sm"><span className="font-semibold">Next:</span> <Words text={asked.next} /></p>
            )}
            {asked.unknownPlaces.length > 0 && <p className="text-xs text-ink-muted">Page: {asked.unknownPlaces.join(", ")}</p>}
            {asked.details.length > 0 && (
              <div className="space-y-2 border-l-2 border-rule pl-3">
                {asked.details.map((block, i) => <Part key={i} block={block} />)}
              </div>
            )}
          </>
        )}
      </div>
    </li>
  );
};
