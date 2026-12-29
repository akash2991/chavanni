import { useState } from "react";

/** A choice from a few, remembered on this device. */
export function useRemembered<V extends string>(name: string, options: readonly V[], first: V): [V, (next: V) => void] {
  const key = `chavanni_${name}`;
  const [value, setValue] = useState<V>(() => {
    try {
      const saved = localStorage.getItem(key);
      return options.find((o) => o === saved) ?? first;
    } catch {
      return first;
    }
  });
  const choose = (next: V) => {
    setValue(next);
    try {
      localStorage.setItem(key, next);
    } catch {
      // Storage is full or blocked: the choice lasts until the page closes.
    }
  };
  return [options.includes(value) ? value : first, choose];
}
