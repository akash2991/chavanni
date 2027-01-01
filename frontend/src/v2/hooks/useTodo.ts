import { useEffect, useSyncExternalStore } from "react";
import { loadTodo, todoSnapshot, watchTodo } from "../lib/todoStore";

/** What was said about the rows of To do. `fresh` asks the server again, as the page itself does when it opens. */
export function useTodo(fresh = false) {
  const snapshot = useSyncExternalStore(watchTodo, todoSnapshot);
  useEffect(() => {
    void loadTodo(fresh);
  }, [fresh]);
  return snapshot;
}
