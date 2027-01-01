/** How many rows of To do are in Now, for the menu. Loaded after the first page, since it reads the whole plan. */
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { readPlan } from "./planning";
import { arrange, itemsOf, peopleIn, type TodoItem } from "./todo";
import { loadTodo, todoSnapshot, watchTodo } from "./todoStore";

type PlanNote = components["schemas"]["PlanningResponse"];

/** Calls `show` with the count now and whenever a row or the person changes. `again()` reads the file anew. */
export function watchNow(show: (count: number) => void): { again: () => void; stop: () => void } {
  let items: TodoItem[] = [];
  let today: string | null = null;
  let on = true;
  const count = () => {
    const { saved, person } = todoSnapshot();
    if (!on || today === null || saved === null) return;
    show(arrange(items, saved, today, person !== null && peopleIn(items).includes(person) ? person : null).now);
  };
  const again = () => {
    void loadTodo();
    apiJson<PlanNote>("/api/planning")
      .then((note) => {
        items = note.text === null ? [] : itemsOf(readPlan(note.text));
        today = note.today;
        count();
      })
      // The page itself says when the plan can't be read.
      .catch(() => undefined);
  };
  const unwatch = watchTodo(count);
  again();
  return {
    again,
    stop: () => {
      on = false;
      unwatch();
    },
  };
}
