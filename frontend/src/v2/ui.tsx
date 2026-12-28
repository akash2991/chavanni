import React, { Suspense } from "react";
import { PageLoadErrorBoundary } from "../components/common/PageLoadError";
import { showsOriginalScreens } from "./choice";

/**
 * The one place that chooses between Chavanni's own app (src/App.tsx) and ours. main.tsx draws what
 * this exports; nothing else in upstream's files knows about our app. See docs/our-screens.md.
 */
const load = (): Promise<{ default: React.ComponentType }> =>
  showsOriginalScreens()
    ? import("./OriginalApp").then((m) => ({ default: m.OriginalApp }))
    : import("./adapted/App").then((m) => ({ default: m.App }));

// Asked for at once, while the theme loads.
const chosen = load();
const Chosen = React.lazy(() => chosen);

export const App: React.FC = () => (
  <PageLoadErrorBoundary>
    <Suspense fallback={null}>
      <Chosen />
    </Suspense>
  </PageLoadErrorBoundary>
);
