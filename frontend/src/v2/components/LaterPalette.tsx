import React, { Suspense, useEffect, useState } from "react";
import type { CommandPaletteProps } from "../adapted/components/common/CommandPalette";
import { PageLoadErrorBoundary } from "../../components/common/PageLoadError";
import { lazyPage } from "../lib/lazyPage";

const Palette = lazyPage(() =>
  import("../adapted/components/common/CommandPalette").then((m) => ({ default: m.CommandPalette }))
);

/**
 * Upstream's quick search and shortcut list, fetched right after the first page rather than with it.
 * Then it stays in the page, closed, so that what is typed after its shortcut lands in it.
 */
export const CommandPalette: React.FC<CommandPaletteProps> = (props) => {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let here = true;
    Palette.loadFile().then(() => here && setReady(true), () => undefined);
    return () => {
      here = false;
    };
  }, []);
  if (!ready && !props.open && !props.shortcutsOpen) return null;
  return (
    <PageLoadErrorBoundary>
      <Suspense fallback={null}>
        <Palette {...props} />
      </Suspense>
    </PageLoadErrorBoundary>
  );
};
