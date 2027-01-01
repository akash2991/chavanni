/**
 * What was said about the rows of To do, kept on the server and shared by every part that shows them:
 * the page, the block on other pages and the count in the menu. A change shows at once and is taken
 * back if the server refuses it.
 */
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { UNTOUCHED, type Saved, type SavedByKey } from "./todo";

type TodoResponse = components["schemas"]["TodoResponse"];

export interface TodoSnapshot {
  /** Null until the server has answered once. */
  saved: SavedByKey | null;
  today: string | null;
  failed: string | null;
  /** The person whose rows show, or null for everyone. Remembered in this browser. */
  person: string | null;
}

const PERSON_KEY = "chavanni_todo_person";
const readPerson = () => {
  try {
    return localStorage.getItem(PERSON_KEY);
  } catch {
    return null;
  }
};

let snapshot: TodoSnapshot = { saved: null, today: null, failed: null, person: readPerson() };
let asking: Promise<void> | null = null;
const listeners = new Set<() => void>();

function set(next: Partial<TodoSnapshot>) {
  snapshot = { ...snapshot, ...next };
  listeners.forEach((listener) => listener());
}

export const todoSnapshot = () => snapshot;

export function watchTodo(listener: () => void): () => void {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

/** Ask the server. Without `again`, only when nothing was asked yet. */
export function loadTodo(again = false): Promise<void> {
  if (asking) return asking;
  if (snapshot.saved !== null && !again) return Promise.resolve();
  asking = apiJson<TodoResponse>("/api/todo")
    .then((answer) => {
      const saved: Record<string, Saved> = {};
      for (const row of answer.rows) saved[row.key] = { state: row.state, until: row.until ?? null, pinned: row.pinned ?? false };
      set({ saved, today: answer.today, failed: null });
    })
    .catch((err) => set({ failed: err instanceof Error ? err.message : "The server did not answer." }))
    .finally(() => (asking = null));
  return asking;
}

/** Save what is said about one row. Resolves to false when it couldn't be saved; the row is then as before. */
export async function sayTodo(key: string, next: Saved): Promise<boolean> {
  const before = snapshot.saved ?? {};
  const after = { ...before };
  if (next.state === "open" && !next.pinned) delete after[key];
  else after[key] = next;
  set({ saved: after, failed: null });
  try {
    await apiJson(`/api/todo/${encodeURIComponent(key)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(next),
    });
    return true;
  } catch (err) {
    const now = { ...(snapshot.saved ?? {}) };
    if (before[key]) now[key] = before[key];
    else delete now[key];
    set({ saved: now, failed: err instanceof Error ? err.message : "It couldn't be saved." });
    return false;
  }
}

export function choosePerson(person: string | null) {
  try {
    if (person === null) localStorage.removeItem(PERSON_KEY);
    else localStorage.setItem(PERSON_KEY, person);
  } catch {
    // Storage is full or blocked: the choice lasts until the page closes.
  }
  set({ person });
}

export const savedFor = (saved: SavedByKey | null, key: string) => saved?.[key] ?? UNTOUCHED;

/** For tests: as when the page was just opened. */
export function forgetTodo() {
  asking = null;
  snapshot = { saved: null, today: null, failed: null, person: readPerson() };
}
