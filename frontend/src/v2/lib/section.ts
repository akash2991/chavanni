import { useEffect, useSyncExternalStore } from "react";

/**
 * The part of a long page that is open. It is in the address as `sec=`, so a reload, Back and a
 * link return to it, and remembered on this device for the next visit.
 */
interface Held {
  /** The page of the menu it belongs to, as the address names it. */
  page: string;
  id: string;
  /** Set by the page once it shows this part; an address alone leaves it false. */
  shown: boolean;
  /** The part a page opens on anyway, which the address needn't say. */
  first: boolean;
}

let held: Held | null = null;
const listeners = new Set<() => void>();

function hold(next: Held | null) {
  if (held?.page === next?.page && held?.id === next?.id && held?.shown === next?.shown && held?.first === next?.first) return;
  held = next;
  listeners.forEach((tell) => tell());
}

const subscribe = (tell: () => void) => {
  listeners.add(tell);
  return () => void listeners.delete(tell);
};

/** Take the part an address names. The app calls it when the address changes from outside. */
export function sectionFromAddress(hash: string) {
  const [page, query] = hash.replace(/^#/, "").split("?");
  const id = new URLSearchParams(query ?? "").get("sec");
  hold(id ? { page, id, shown: false, first: false } : null);
}

if (typeof window !== "undefined") sectionFromAddress(window.location.hash);

/** What the address of `page` says of its open part: `sec=…`, or null on the part it opens on. */
export function sectionParam(page: string): string | null {
  return held && held.page === page && !held.first ? `sec=${encodeURIComponent(held.id)}` : null;
}

/** Redraws the app when the open part changes, so it can correct the address. */
export const useSectionInAddress = (page: string): string | null =>
  useSyncExternalStore(subscribe, () => sectionParam(page));

const storageKey = (page: string) => `chavanni_section_${page}`;

function remembered(page: string): string | null {
  try {
    return localStorage.getItem(storageKey(page));
  } catch {
    return null;
  }
}

/**
 * The open part of `page`, from `ids`, and how to change it. The first of `ids` opens when neither
 * the address nor this device names another.
 */
export function useSection<V extends string>(page: string, ids: readonly V[]): [V, (next: V) => void] {
  const now = useSyncExternalStore(subscribe, () => held);
  const named = now && now.page === page ? ids.find((id) => id === now.id) : undefined;
  const saved = remembered(page);
  const value = named ?? ids.find((id) => id === saved) ?? ids[0];
  const first = value === ids[0];
  useEffect(() => {
    hold({ page, id: value, shown: true, first });
  }, [page, value, first]);
  // Another page must not inherit this one's part.
  useEffect(() => () => void (held?.page === page && held.shown && hold(null)), [page]);
  const choose = (next: V) => {
    try {
      localStorage.setItem(storageKey(page), next);
    } catch {
      // Storage is full or blocked: the address still has it.
    }
    hold({ page, id: next, shown: true, first: next === ids[0] });
  };
  return [value, choose];
}
