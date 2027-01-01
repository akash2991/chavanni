import React, { useId, useState } from "react";
import { Badge, Button, buttonClass, IconButton, Input, Popover, cx } from "../../../components/ui";
import { Check, Clock, X } from "../../../components/ui/icons";
import { formatDayMonth } from "../../../lib/istDate";
import { askFor } from "../../lib/answerLink";
import { placeLink } from "../../lib/planning";
import { dayAfter, dueMark, type Saved, type TodoItem } from "../../lib/todo";
import { Pin, PinOff } from "../icons";
import { Words } from "../PlainMarkdown";

const MARK = {
  error: "bg-error-soft text-error border-error/40",
  warning: "bg-warning-soft text-warning border-warning/40",
  neutral: "bg-surface-sunken text-ink-muted border-rule",
};
const LEVEL_WORDS = { must: "Must", should: "Should", could: "Could" };

/** Where a row belongs, as a small link. A question without a page of its own opens on Answers. */
export const PlaceLink: React.FC<{ item: TodoItem }> = ({ item }) => {
  const to = item.places[0] === undefined
    ? item.question && { label: "Answers", href: "#planning" }
    : placeLink(item.places[0]);
  if (!to) return null;
  return (
    <a
      href={to.href}
      onClick={() => item.question && to.href === "#planning" && askFor(item.question.key)}
      className={buttonClass("link", "sm", "min-h-6 shrink-0")}
    >
      {to.label} →
    </a>
  );
};

/** Put a row off: a week, a month, or until a day. */
const Later: React.FC<{ what: string; today: string; onUntil: (day: string) => void }> = ({ what, today, onUntil }) => {
  const [day, setDay] = useState("");
  const tomorrow = dayAfter(today, 1);
  return (
    <Popover
      title="Put off until"
      align="end"
      className="w-60"
      trigger={
        <IconButton label={`Later: ${what}`} size="sm">
          <Clock />
        </IconButton>
      }
    >
      <div className="flex flex-wrap gap-1.5 text-ink">
        <Button size="sm" onClick={() => onUntil(dayAfter(today, 7))}>1 week</Button>
        <Button size="sm" onClick={() => onUntil(dayAfter(today, 30))}>1 month</Button>
        <form
          className="flex w-full items-center gap-1.5 pt-1"
          onSubmit={(e) => {
            e.preventDefault();
            if (day >= tomorrow) onUntil(day);
          }}
        >
          <Input type="date" size="sm" aria-label="A day" min={tomorrow} value={day} onChange={(e) => setDay(e.target.value)} />
          <Button size="sm" type="submit" disabled={day < tomorrow}>Set</Button>
        </form>
      </div>
    </Popover>
  );
};

export interface TodoRowProps {
  item: TodoItem;
  saved: Saved;
  today: string;
  onSay: (item: TodoItem, next: Saved, did: string) => void;
}

/**
 * One thing to do, on one line: the days left, the action, who, and where it belongs. The why opens on a
 * click. Done, Later, Not needed and Pin are the only other things on the row.
 */
export const TodoRow: React.FC<TodoRowProps> = ({ item, saved, today, onSay }) => {
  const [open, setOpen] = useState(false);
  const id = useId();
  const mark = dueMark(item, today);
  const asked = item.question;
  return (
    <li className="px-2 py-1 sm:px-3">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 sm:flex-nowrap">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={`${id}-more`}
          onClick={() => setOpen((was) => !was)}
          className="flex min-h-8 min-w-0 flex-1 basis-full items-center gap-2.5 text-left sm:basis-0"
        >
          <span
            title={item.due ? `By ${formatDayMonth(item.due, new Date(today))}` : mark.says}
            className={cx(
              "inline-flex h-5 w-[4.25rem] shrink-0 items-center justify-center rounded-badge text-xs font-semibold tabular-nums",
              // A row without a day has no mark to read, only its place kept.
              item.due === null ? "text-ink-muted" : cx("border", MARK[mark.tone]),
            )}
          >
            <span aria-hidden>{mark.text}</span>
            <span className="sr-only">{mark.says}.</span>
          </span>
          <span className={cx("min-w-0 text-base", (open || item.level === "must") && "font-semibold", !open && "sm:truncate")}>
            {/* What matters most is above the rest of its group, so it must look different too. */}
            {item.level === "must" && <span className="sr-only">Must: </span>}
            <Words text={item.what} />
          </span>
        </button>
        <span className="ml-[4.875rem] flex min-w-0 flex-1 flex-wrap items-center gap-x-2 sm:ml-0 sm:flex-none sm:flex-nowrap">
          {item.who && <Badge><span className="sr-only">Who: </span>{item.who}</Badge>}
          <PlaceLink item={item} />
        </span>
        <span className="flex shrink-0 items-center">
          <IconButton label={`Done: ${item.what}`} size="sm" onClick={() => onSay(item, { ...saved, state: "done", until: null }, "Done")}>
            <Check />
          </IconButton>
          <Later what={item.what} today={today} onUntil={(until) => onSay(item, { ...saved, state: "later", until }, "Put off")} />
          <IconButton
            label={`Not needed: ${item.what}`} size="sm"
            onClick={() => onSay(item, { ...saved, state: "not_needed", until: null }, "Not needed")}
          >
            <X />
          </IconButton>
          <IconButton
            label={`${saved.pinned ? "Unpin" : "Pin"}: ${item.what}`} size="sm" aria-pressed={saved.pinned}
            onClick={() => onSay(item, { ...saved, pinned: !saved.pinned }, saved.pinned ? "Unpinned" : "Pinned")}
          >
            {saved.pinned ? <PinOff className="text-accent" /> : <Pin />}
          </IconButton>
        </span>
      </div>
      <div id={`${id}-more`} hidden={!open} className="max-w-4xl space-y-1 pb-2 pl-[4.875rem] text-sm text-ink-muted">
        {open && (
          <>
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
              {!asked && <Badge variant="outline" tone={item.level === "must" ? "warning" : "neutral"}>{LEVEL_WORDS[item.level]}</Badge>}
              {asked && <Badge variant="outline">Waits for an answer</Badge>}
              <span>{item.due ? `By ${formatDayMonth(item.due, new Date(today))}` : item.by ? `By ${item.by}` : "No date"}</span>
            </p>
            {[item.why, ...item.more, asked?.short ?? ""].filter(Boolean).map((line, i) => (
              <p key={i}><Words text={line} /></p>
            ))}
            {asked?.next && <p><span className="font-semibold text-ink">Next:</span> <Words text={asked.next} /></p>}
          </>
        )}
      </div>
    </li>
  );
};
