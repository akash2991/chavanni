import React, { useEffect, useId, useState } from "react";
import { Badge, Button, buttonClass, Callout, Card, IconButton, SegmentedControl } from "../../components/ui";
import { ChevronDown, ChevronRight, X } from "../../components/ui/icons";
import { formatDayMonth } from "../../lib/istDate";
import { LoadError } from "../components/LoadError";
import { Words } from "../components/PlainMarkdown";
import { FromTheApp, type FromTheAppProps } from "../components/todo/FromTheApp";
import { TodoRow } from "../components/todo/TodoRow";
import { usePlan } from "../hooks/usePlan";
import { useTodo } from "../hooks/useTodo";
import { arrange, GROUP_LABELS, itemsOf, peopleIn, UNTOUCHED, type Saved, type TodoItem } from "../lib/todo";
import { choosePerson, loadTodo, savedFor, sayTodo } from "../lib/todoStore";

// A value of its own: the switch marks nothing as chosen for an empty one.
const EVERYONE = "*";

/** What a row that is away says in place of its days left. */
function awayWord(item: TodoItem, saved: Saved, today: string) {
  if (item.doneInFile) return "Done in the plan";
  if (saved.state === "later" && saved.until) return `Back on ${formatDayMonth(saved.until, new Date(today))}`;
  return saved.state === "not_needed" ? "Not needed" : "Done";
}

/**
 * Everything to act on, in one list: the plan's steps, the questions that wait for an answer and, below,
 * what the app itself found. The most pressing is always on top; each row can be triaged in one click.
 */
export const TodoPage: React.FC<FromTheAppProps> = (app) => {
  const { privacy } = app;
  const { loaded, plan, failed, retry } = usePlan(privacy, true);
  const { saved, today, failed: todoFailed, person } = useTodo(true);
  const [last, setLast] = useState<{ item: TodoItem; before: Saved; did: string } | null>(null);
  const [awayOpen, setAwayOpen] = useState(false);
  const id = useId();
  // A message about one row doesn't outlive the list it was about.
  useEffect(() => setLast(null), [person]);

  const say = (item: TodoItem, next: Saved, did: string) => {
    const before = savedFor(saved, item.key);
    setLast({ item, before, did });
    void sayTodo(item.key, next).then((kept) => !kept && setLast(null));
  };

  const items = plan ? itemsOf(plan) : [];
  const people = peopleIn(items);
  const shown = person !== null && people.includes(person) ? person : null;
  const ready = loaded && saved !== null && today !== null;
  const list = ready ? arrange(items, saved, today, shown) : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">To do</h1>
        {people.length > 1 && (
          <SegmentedControl
            label="Whose" size="sm" value={shown ?? EVERYONE}
            onValueChange={(next) => choosePerson(next === EVERYONE ? null : next)}
            items={[{ value: EVERYONE, label: "Everyone" }, ...people.map((name) => ({ value: name, label: name }))]}
          />
        )}
      </div>

      {failed && <LoadError title="The plan couldn't be opened" message={failed} onRetry={retry} />}
      {todoFailed && (
        <Callout tone="error" action={<Button size="sm" onClick={() => void loadTodo(true)}>Try again</Button>}>
          {saved === null ? "What you marked done or put off couldn't be loaded." : "That couldn't be saved."} {todoFailed}
        </Callout>
      )}
      {!failed && !todoFailed && !ready && <p role="status" className="text-sm text-ink-muted">Loading…</p>}

      {list && today && saved && (
        <>
          {loaded && !plan && (
            <p className="max-w-3xl text-sm text-ink-muted">
              Steps and questions come from PLANNING.md in the data folder. There is none yet; the user guide has its layout.
            </p>
          )}
          {plan && list.groups.length === 0 && (
            <p className="text-sm text-ink-muted">
              {shown ? `Nothing open for ${shown}.` : "Nothing open."} <a href="#planning" className={buttonClass("link", "sm", "min-h-6")}>Answers →</a>
            </p>
          )}
          {list.groups.map((group) => (
            <section key={group.name} aria-labelledby={`${id}-${group.name}`} className="space-y-1.5">
              <h2 id={`${id}-${group.name}`} className="cv-eyebrow">
                {GROUP_LABELS[group.name]} <span className="font-mono-figure">· {group.items.length}</span>
              </h2>
              <Card as="ul" className="divide-y divide-rule">
                {group.items.map((item) => (
                  <TodoRow key={item.key} item={item} saved={savedFor(saved, item.key)} today={today} onSay={say} />
                ))}
              </Card>
            </section>
          ))}
        </>
      )}

      <FromTheApp {...app} />

      {list && today && saved && list.away.length > 0 && (
        <section className="space-y-1.5">
          <Button
            variant="ghost" size="sm" className="-ml-2.5" aria-expanded={awayOpen} aria-controls={`${id}-away`}
            icon={awayOpen ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
            onClick={() => setAwayOpen((was) => !was)}
          >
            Done and put off ({list.away.length})
          </Button>
          <Card as="ul" id={`${id}-away`} hidden={!awayOpen} className="divide-y divide-rule">
            {awayOpen && list.away.map((item) => {
              const was = savedFor(saved, item.key);
              return (
                <li key={item.key} className="flex flex-wrap items-center gap-x-3 px-3 py-1 text-sm sm:flex-nowrap">
                  <Badge className="shrink-0">{awayWord(item, was, today)}</Badge>
                  <span className="min-w-0 flex-1 basis-full text-ink-muted sm:basis-0 sm:truncate"><Words text={item.what} /></span>
                  {!item.doneInFile && (
                    <Button
                      variant="ghost" size="sm" aria-label={`Bring back: ${item.what}`}
                      onClick={() => say(item, { ...UNTOUCHED, pinned: was.pinned }, "Brought back")}
                    >
                      Bring back
                    </Button>
                  )}
                </li>
              );
            })}
          </Card>
        </section>
      )}

      {last && (
        <div role="status" className="sticky bottom-20 z-(--z-lifted) md:bottom-3">
          <Callout
            tone="success" role="none"
            action={
              <span className="flex items-center gap-1">
                <Button
                  size="sm"
                  onClick={() => {
                    void sayTodo(last.item.key, last.before);
                    setLast(null);
                  }}
                >
                  Undo
                </Button>
                <IconButton label="Close this message" size="sm" onClick={() => setLast(null)}><X /></IconButton>
              </span>
            }
          >
            <span className="line-clamp-1">{last.did}: {last.item.what}</span>
          </Callout>
        </div>
      )}
    </div>
  );
};
