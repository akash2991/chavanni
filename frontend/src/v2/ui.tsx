import React, { Suspense, useEffect } from "react";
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

/**
 * An address that changes after the app's code has read it, but before the app is there to follow it,
 * such as a sign-in link just opened. The app gets it once it is there.
 */
let codeIsHere = false;
let missed: string | null = null;
void chosen.then(
  () => (codeIsHere = true),
  () => undefined
);
const noteAddress = (e: HashChangeEvent) => {
  if (codeIsHere && e.newURL === window.location.href) missed = e.newURL;
};
window.addEventListener("hashchange", noteAddress);

const AppIsThere: React.FC = () => {
  useEffect(() => {
    window.removeEventListener("hashchange", noteAddress);
    if (missed === null) return;
    window.history.replaceState(null, "", missed);
    missed = null;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  }, []);
  return null;
};

export const App: React.FC = () => (
  <PageLoadErrorBoundary>
    <Suspense fallback={null}>
      <Chosen />
      <AppIsThere />
    </Suspense>
  </PageLoadErrorBoundary>
);
