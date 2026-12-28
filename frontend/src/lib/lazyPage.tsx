import React, { useState } from "react";

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- the same bound as React.lazy
type AnyComponent = React.ComponentType<any>;

export type LazyPage<T extends AnyComponent> = React.FC<React.ComponentProps<T>> & {
  /** Fetch its file now, so that it can be shown without a loader later. */
  loadFile: () => Promise<unknown>;
};

/**
 * Like `React.lazy`, but shown straight away once its file is here. `React.lazy` shows the loader
 * even then, and React keeps a loader up for at least 0.3 seconds.
 */
export function lazyPage<T extends AnyComponent>(load: () => Promise<{ default: T }>): LazyPage<T> {
  let ready: T | null = null;
  const loadFile = () =>
    load().then((file) => {
      ready = file.default;
      return file;
    });
  const Lazy = React.lazy(loadFile);
  const Page = (props: React.ComponentProps<T>) => {
    // Chosen once: changing it while the page is open would start the page afresh.
    const [Shown] = useState<React.ElementType>(() => ready ?? Lazy);
    return <Shown {...props} />;
  };
  return Object.assign(Page, { loadFile });
}
