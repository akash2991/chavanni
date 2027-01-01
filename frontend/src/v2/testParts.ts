import { fireEvent, screen } from "@testing-library/react";

/** Open a part of a long page from its strip, by the start of its name. */
export function openPart(name: string) {
  const tab = screen.getAllByRole("tab").find((t) => t.textContent?.startsWith(name));
  if (!tab) throw new Error(`No part named ${name}`);
  fireEvent.click(tab);
}
