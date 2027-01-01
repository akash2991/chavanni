import { useEffect, useRef, useState } from "react";

/**
 * How many rows of To do are in Now, for the menu. What counts them is fetched after the first page, and
 * reads the plan again when To do opens or another page is chosen a while later.
 */
export function useTodoCount(signedIn: boolean, page: string): number {
  const [count, setCount] = useState(0);
  const watch = useRef<{ again: () => void; stop: () => void } | null>(null);
  const askedAt = useRef(0);
  useEffect(() => {
    if (!signedIn) return;
    let here = true;
    void import("../lib/todoBadge").then(({ watchNow }) => {
      if (!here) return;
      askedAt.current = Date.now();
      watch.current = watchNow(setCount);
    }).catch(() => undefined);
    return () => {
      here = false;
      watch.current?.stop();
      watch.current = null;
    };
  }, [signedIn]);
  useEffect(() => {
    if (!watch.current || (page !== "todo" && Date.now() - askedAt.current < 10 * 60 * 1000)) return;
    askedAt.current = Date.now();
    watch.current.again();
  }, [page]);
  return signedIn ? count : 0;
}
