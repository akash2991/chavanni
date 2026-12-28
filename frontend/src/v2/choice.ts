import { reload } from "./reload";

/** Which screens this browser shows: ours, unless the original ones were chosen here. */
const KEY = "chavanni_screens";

export function showsOriginalScreens(): boolean {
  try {
    return localStorage.getItem(KEY) === "original";
  } catch {
    return false;
  }
}

// A reload, so that neither set of screens has the other's styles or loaded data. The browser asks
// first when something typed isn't saved.
function choose(screens: "original" | "ours") {
  try {
    localStorage.setItem(KEY, screens);
  } catch {
    return; // The browser keeps nothing for this site, so a reload would show the same screens.
  }
  reload();
}

export const showOriginalScreens = () => choose("original");
export const showOurScreens = () => choose("ours");
